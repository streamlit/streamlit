/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2026)
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  type Mock,
  vi,
} from "vitest"

import { BackMsg, ForwardMsg } from "@streamlit/protobuf"

import { ConnectionState } from "./ConnectionState"
import { McpBridgeConnection } from "./McpBridgeConnection"
import { McpToolError, type McpViewHost } from "./McpViewHost"

type Call = { name: string; args: Record<string, unknown> }
type Handler = (call: Call) => unknown

const SESSION_ID = "s_1"

function encodeForward(msg: ForwardMsg): string {
  return btoa(String.fromCharCode(...ForwardMsg.encode(msg).finish()))
}

/** A `view_load` result: `cursor` is null for the last one. */
function loaded(cursor: string | null, messages: ForwardMsg[] = []): unknown {
  return { cursor, messages: messages.map(encodeForward) }
}

function makeHost(
  handler: Handler,
  sessionId: Promise<string> = Promise.resolve(SESSION_ID)
): { host: McpViewHost; calls: Call[] } {
  const calls: Call[] = []
  const host: McpViewHost = {
    sessionId,
    callTool: async (name, args) => {
      const call = { name, args }
      calls.push(call)
      return await handler(call)
    },
    notifySizeChanged: vi.fn(),
    onSessionEnded: vi.fn(),
    close: vi.fn(),
  }
  return { host, calls }
}

/** A `view_load` that waits until the test answers it. */
function pollQueue(): {
  handler: Handler
  answer: (result: unknown) => void
  fail: (error: Error) => void
} {
  const waiting: {
    resolve: (r: unknown) => void
    reject: (e: Error) => void
  }[] = []
  return {
    handler: call => {
      if (call.name !== "view_load") {
        return {}
      }
      return new Promise((resolve, reject) => {
        waiting.push({ resolve, reject })
      })
    },
    answer: result => waiting.shift()?.resolve(result),
    fail: error => waiting.shift()?.reject(error),
  }
}

async function flush(): Promise<void> {
  await vi.advanceTimersByTimeAsync(0)
}

interface Setup {
  connection: McpBridgeConnection
  calls: Call[]
  onMessage: Mock
  states: ConnectionState[]
  onConnectionError: Mock
}

function setup(handler: Handler, sessionId?: Promise<string>): Setup {
  const { host, calls } = makeHost(handler, sessionId)
  const onMessage = vi.fn()
  const states: ConnectionState[] = []
  const onConnectionError = vi.fn()
  const connection = new McpBridgeConnection({
    host,
    onMessage,
    onConnectionStateChange: state => states.push(state),
    onConnectionError,
  })
  return { connection, calls, onMessage, states, onConnectionError }
}

describe("McpBridgeConnection", () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  describe("receiving", () => {
    it("loads from the start and reports connected after the last result", async () => {
      const polls = pollQueue()
      const { calls, onMessage, states } = setup(polls.handler)
      await flush()

      expect(calls).toEqual([
        { name: "view_load", args: { session_id: SESSION_ID } },
      ])
      expect(states).toEqual([ConnectionState.CONNECTING])

      polls.answer(loaded("2", [new ForwardMsg({ newSession: {} })]))
      await flush()

      // The snapshot has more: ask for the rest, and not connected yet.
      expect(calls[1]).toEqual({
        name: "view_load",
        args: { session_id: SESSION_ID, cursor: "2" },
      })
      expect(states).toEqual([ConnectionState.CONNECTING])

      polls.answer(loaded(null, [new ForwardMsg({ scriptFinished: 0 })]))
      await flush()

      expect(onMessage).toHaveBeenCalledTimes(2)
      expect(onMessage.mock.calls[0][0].type).toBe("newSession")
      expect(onMessage.mock.calls[1][0].type).toBe("scriptFinished")
      expect(states).toEqual([
        ConnectionState.CONNECTING,
        ConnectionState.CONNECTED,
      ])
      // A snapshot is complete: nothing is asked for after it.
      expect(calls).toHaveLength(2)
    })

    it("delivers the messages before it reports connected", async () => {
      const polls = pollQueue()
      const order: string[] = []
      const { host } = makeHost(polls.handler)
      const connection = new McpBridgeConnection({
        host,
        onMessage: msg => order.push(`message:${msg.type}`),
        onConnectionStateChange: state => order.push(`state:${state}`),
        onConnectionError: vi.fn(),
      })
      await flush()
      polls.answer(loaded(null, [new ForwardMsg({ newSession: {} })]))
      await flush()

      expect(order).toEqual([
        "state:CONNECTING",
        "message:newSession",
        "state:CONNECTED",
      ])
      connection.disconnect()
    })

    it("fails without loading when the host does not accept the view", async () => {
      const { calls, states, onConnectionError } = setup(
        pollQueue().handler,
        Promise.reject(new Error("The host did not accept the view: no"))
      )
      await flush()

      expect(calls).toHaveLength(0)
      expect(states).toEqual([
        ConnectionState.CONNECTING,
        ConnectionState.DISCONNECTED_FOREVER,
      ])
      expect(onConnectionError).toHaveBeenCalledWith({
        message: "The host did not accept the view: no",
      })
    })

    it("fails without retrying when a message cannot be decoded", async () => {
      const polls = pollQueue()
      const { calls, onMessage, states, onConnectionError } = setup(
        polls.handler
      )
      await flush()
      polls.answer({ cursor: "2", messages: ["not base64!"] })
      await vi.advanceTimersByTimeAsync(60_000)

      expect(onMessage).not.toHaveBeenCalled()
      expect(states).toEqual([
        ConnectionState.CONNECTING,
        ConnectionState.DISCONNECTED_FOREVER,
      ])
      expect(onConnectionError).toHaveBeenCalledWith({
        message: expect.any(String),
      })
      expect(calls).toHaveLength(1)
    })

    it("ends without an error when the session no longer exists", async () => {
      const polls = pollQueue()
      const { states, onConnectionError } = setup(polls.handler)
      await flush()
      polls.fail(new McpToolError("unknown_session", "unknown"))
      await flush()

      expect(states.at(-1)).toBe(ConnectionState.DISCONNECTED_FOREVER)
      expect(onConnectionError).not.toHaveBeenCalled()
    })

    it("retries a failed call after a delay", async () => {
      const polls = pollQueue()
      const { calls, states } = setup(polls.handler)
      await flush()
      polls.fail(new Error("network"))
      await flush()

      expect(calls).toHaveLength(1)
      expect(states.at(-1)).toBe(ConnectionState.CONNECTING)

      await vi.advanceTimersByTimeAsync(1000)
      expect(calls).toHaveLength(2)
    })

    it("stops loading and reports disconnected after disconnect", async () => {
      const polls = pollQueue()
      const { connection, calls, states } = setup(polls.handler)
      await flush()
      connection.disconnect()
      polls.answer(loaded("1"))
      await flush()

      expect(calls).toHaveLength(1)
      expect(states).toEqual([
        ConnectionState.CONNECTING,
        ConnectionState.DISCONNECTED_FOREVER,
      ])
    })

    it.each([
      [
        "a result",
        (polls: ReturnType<typeof pollQueue>) =>
          polls.answer(loaded(null, [new ForwardMsg({ newSession: {} })])),
      ],
      [
        "a tool error",
        (polls: ReturnType<typeof pollQueue>) =>
          polls.fail(new McpToolError("invalid_request", "changed")),
      ],
      [
        "a failed call",
        (polls: ReturnType<typeof pollQueue>) =>
          polls.fail(new Error("network")),
      ],
    ])("ignores %s that arrives after disconnect", async (_, settle) => {
      const polls = pollQueue()
      const { connection, onMessage, states, onConnectionError } = setup(
        polls.handler
      )
      await flush()
      connection.disconnect()
      settle(polls)
      await vi.advanceTimersByTimeAsync(10_000)

      expect(onMessage).not.toHaveBeenCalled()
      expect(onConnectionError).not.toHaveBeenCalled()
      expect(states).toEqual([
        ConnectionState.CONNECTING,
        ConnectionState.DISCONNECTED_FOREVER,
      ])
    })
  })

  describe("sending", () => {
    it("drops every message, because the view is read-only", async () => {
      const { connection, calls } = setup(pollQueue().handler)
      connection.sendMessage(
        new BackMsg({ rerunScript: { queryString: "a=1" } })
      )
      connection.sendMessage(new BackMsg({ stopScript: true }))
      await flush()

      expect(calls.map(call => call.name)).not.toContain("view_send")
      expect(calls.every(call => call.name === "view_load")).toBe(true)
    })
  })
})
