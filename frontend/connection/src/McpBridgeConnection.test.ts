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
import {
  BUSY_RETRY_DELAY_MS,
  McpBridgeConnection,
} from "./McpBridgeConnection"
import { McpToolError, type McpViewHost } from "./McpViewHost"

type Call = { name: string; args: Record<string, unknown> }
type Handler = (call: Call) => unknown

const SESSION_ID = "s_1"

function encodeForward(msg: ForwardMsg): string {
  return btoa(String.fromCharCode(...ForwardMsg.encode(msg).finish()))
}

function decodeBack(encoded: string): BackMsg {
  return BackMsg.decode(Uint8Array.from(atob(encoded), c => c.charCodeAt(0)))
}

function live(cursor: string, messages: ForwardMsg[] = []): unknown {
  return { state: "live", cursor, messages: messages.map(encodeForward) }
}

function makeHost(handler: Handler): { host: McpViewHost; calls: Call[] } {
  const calls: Call[] = []
  const host: McpViewHost = {
    sessionId: Promise.resolve(SESSION_ID),
    callTool: async (name, args) => {
      const call = { name, args }
      calls.push(call)
      return await handler(call)
    },
    notifySizeChanged: vi.fn(),
    close: vi.fn(),
  }
  return { host, calls }
}

/** A `view_poll` that waits until the test answers it. */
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
      if (call.name !== "view_poll") {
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

function setup(handler: Handler): Setup {
  const { host, calls } = makeHost(handler)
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
    it("polls without a cursor first, then with the cursor it was given", async () => {
      const polls = pollQueue()
      const { calls, onMessage, states } = setup(polls.handler)
      await flush()

      expect(calls).toEqual([
        { name: "view_poll", args: { session_id: SESSION_ID } },
      ])
      expect(states).toEqual([ConnectionState.CONNECTING])

      polls.answer(
        live("v.2", [
          new ForwardMsg({ newSession: {} }),
          new ForwardMsg({ scriptFinished: 0 }),
        ])
      )
      await flush()

      expect(onMessage).toHaveBeenCalledTimes(2)
      expect(onMessage.mock.calls[0][0].type).toBe("newSession")
      expect(onMessage.mock.calls[1][0].type).toBe("scriptFinished")
      expect(states).toEqual([
        ConnectionState.CONNECTING,
        ConnectionState.CONNECTED,
      ])
      expect(calls[1]).toEqual({
        name: "view_poll",
        args: { session_id: SESSION_ID, cursor: "v.2" },
      })
    })

    it("delivers the first messages before it reports connected", async () => {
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
      polls.answer(live("v.1", [new ForwardMsg({ newSession: {} })]))
      await flush()
      connection.disconnect()

      expect(order).toEqual([
        "state:CONNECTING",
        "message:newSession",
        "state:CONNECTED",
      ])
    })

    it("ends when the view moved to a newer one", async () => {
      const polls = pollQueue()
      const { calls, states, onConnectionError } = setup(polls.handler)
      await flush()
      polls.answer({ state: "replaced", cursor: null, messages: [] })
      await flush()

      expect(states.at(-1)).toBe(ConnectionState.DISCONNECTED_FOREVER)
      expect(onConnectionError).toHaveBeenCalledWith({
        message: "This view moved to a newer one.",
      })
      expect(calls).toHaveLength(1)
    })

    it("starts over without a cursor when the session lost its place", async () => {
      const polls = pollQueue()
      const { calls } = setup(polls.handler)
      await flush()
      polls.answer(live("v.5"))
      await flush()
      polls.answer({ state: "lost", cursor: null, messages: [] })
      await flush()

      expect(calls.map(call => call.args.cursor)).toEqual([
        undefined,
        "v.5",
        undefined,
      ])
    })

    it("ends with a message when the session no longer exists", async () => {
      const polls = pollQueue()
      const { states, onConnectionError } = setup(polls.handler)
      await flush()
      polls.fail(new McpToolError("unknown_session", "unknown"))
      await flush()

      expect(states.at(-1)).toBe(ConnectionState.DISCONNECTED_FOREVER)
      expect(onConnectionError.mock.calls[0][0].message).toContain(
        "The session has ended"
      )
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

    it("stops polling after disconnect", async () => {
      const polls = pollQueue()
      const { connection, calls } = setup(polls.handler)
      await flush()
      connection.disconnect()
      polls.answer(live("v.1"))
      await flush()

      expect(calls).toHaveLength(1)
    })
  })

  describe("sending", () => {
    const rerun = (query: string): BackMsg =>
      new BackMsg({ rerunScript: { queryString: query } })
    const sentTypes = (calls: Call[]): (string | undefined)[] =>
      calls
        .filter(call => call.name === "view_send")
        .map(call => decodeBack(call.args.message as string).type)

    it("sends a message encoded as a BackMsg for the session", async () => {
      const { connection, calls } = setup(pollQueue().handler)
      connection.sendMessage(rerun("a=1"))
      await flush()

      const [send] = calls.filter(call => call.name === "view_send")
      expect(send.args.session_id).toBe(SESSION_ID)
      expect(
        decodeBack(send.args.message as string).rerunScript?.queryString
      ).toBe("a=1")
    })

    it("sends one message at a time, in order", async () => {
      let release: () => void = () => {}
      const { connection, calls } = setup(call => {
        if (call.name === "view_send") {
          return new Promise<void>(resolve => {
            release = resolve
          })
        }
        return new Promise(() => {})
      })
      connection.sendMessage(rerun("1"))
      connection.sendMessage(new BackMsg({ stopScript: true }))
      await flush()

      expect(sentTypes(calls)).toEqual(["rerunScript"])
      release()
      await flush()
      expect(sentTypes(calls)).toEqual(["rerunScript", "stopScript"])
    })

    it("replaces a rerun that is still queued with a newer one, not one in flight", async () => {
      let release: () => void = () => {}
      const { connection, calls } = setup(call => {
        if (call.name === "view_send") {
          return new Promise<void>(resolve => {
            release = resolve
          })
        }
        return new Promise(() => {})
      })
      connection.sendMessage(rerun("first"))
      await flush()
      connection.sendMessage(rerun("second"))
      connection.sendMessage(rerun("third"))
      await flush()
      release()
      await flush()
      release()
      await flush()

      const queries = calls
        .filter(call => call.name === "view_send")
        .map(
          call =>
            decodeBack(call.args.message as string).rerunScript?.queryString
        )
      expect(queries).toEqual(["first", "third"])
    })

    it("keeps a stop between two reruns, and every message of another type", async () => {
      let release: () => void = () => {}
      const { connection, calls } = setup(call => {
        if (call.name === "view_send") {
          return new Promise<void>(resolve => {
            release = resolve
          })
        }
        return new Promise(() => {})
      })
      connection.sendMessage(rerun("first"))
      await flush()
      connection.sendMessage(rerun("second"))
      connection.sendMessage(new BackMsg({ stopScript: true }))
      connection.sendMessage(rerun("third"))
      await flush()
      for (let i = 0; i < 4; i++) {
        release()
        await flush()
      }

      expect(sentTypes(calls)).toEqual([
        "rerunScript",
        "rerunScript",
        "stopScript",
        "rerunScript",
      ])
    })

    it("retries a message the session refused as busy", async () => {
      let busy = 2
      const { connection, calls } = setup(call => {
        if (call.name === "view_send" && busy-- > 0) {
          throw new McpToolError("session_busy", "busy")
        }
        return new Promise(() => {})
      })
      connection.sendMessage(rerun("x"))
      await flush()
      expect(sentTypes(calls)).toHaveLength(1)

      await vi.advanceTimersByTimeAsync(BUSY_RETRY_DELAY_MS)
      expect(sentTypes(calls)).toHaveLength(2)
      await vi.advanceTimersByTimeAsync(BUSY_RETRY_DELAY_MS)
      expect(sentTypes(calls)).toHaveLength(3)
      await vi.advanceTimersByTimeAsync(BUSY_RETRY_DELAY_MS * 5)
      expect(sentTypes(calls)).toHaveLength(3)
    })

    it("drops a message the server refuses and sends the next", async () => {
      let first = true
      const { connection, calls } = setup(call => {
        if (call.name === "view_send" && first) {
          first = false
          throw new McpToolError("invalid_request", "no")
        }
        return new Promise(() => {})
      })
      connection.sendMessage(new BackMsg({ stopScript: true }))
      connection.sendMessage(rerun("next"))
      await flush()

      expect(sentTypes(calls)).toEqual(["stopScript", "rerunScript"])
    })

    it("retries a send that failed in transit", async () => {
      let failing = true
      const { connection, calls } = setup(call => {
        if (call.name === "view_send" && failing) {
          failing = false
          throw new Error("network")
        }
        return new Promise(() => {})
      })
      connection.sendMessage(rerun("x"))
      await flush()
      expect(sentTypes(calls)).toHaveLength(1)

      await vi.advanceTimersByTimeAsync(1000)
      expect(sentTypes(calls)).toHaveLength(2)
    })
  })
})
