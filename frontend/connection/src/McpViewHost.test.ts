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

import { describe, expect, it, vi } from "vitest"

import {
  connectToMcpViewHost,
  getRegisteredMcpViewHost,
  McpToolError,
  registerMcpViewHost,
} from "./McpViewHost"

interface Posted {
  jsonrpc: string
  id?: number
  method?: string
  params?: Record<string, unknown>
}

interface FakeWindow {
  win: Window
  posted: Posted[]
  fromHost: (data: unknown, source?: unknown) => void
  listeners: Set<(event: MessageEvent) => void>
}

/** The `id` of the request the view posted last. */
function lastId(posted: Posted[]): number {
  const id = posted.at(-1)?.id
  if (id === undefined) {
    throw new Error("The view has posted no request.")
  }
  return id
}

/** A window whose parent is a fake host the test talks to. */
function fakeWindow(): FakeWindow {
  const posted: Posted[] = []
  const parent = { postMessage: (message: Posted) => posted.push(message) }
  const listeners = new Set<(event: MessageEvent) => void>()
  const win = {
    parent,
    addEventListener: (_: string, listener: (event: MessageEvent) => void) =>
      listeners.add(listener),
    removeEventListener: (
      _: string,
      listener: (event: MessageEvent) => void
    ) => listeners.delete(listener),
  } as unknown as Window
  const fromHost = (data: unknown, source: unknown = parent): void =>
    listeners.forEach(listener => listener({ source, data } as MessageEvent))
  return { win, posted, fromHost, listeners }
}

const result = (id: number, value: unknown): object => ({
  jsonrpc: "2.0",
  id,
  result: value,
})

describe("connectToMcpViewHost", () => {
  it("starts the handshake and confirms it once the host answers", async () => {
    const { win, posted, fromHost } = fakeWindow()
    connectToMcpViewHost(win)

    expect(posted).toHaveLength(1)
    expect(posted[0]).toMatchObject({ method: "ui/initialize", id: 1 })
    expect(posted[0].params).toHaveProperty("appInfo.name", "streamlit-view")
    expect(posted[0].params).not.toHaveProperty("clientInfo")

    fromHost(result(1, {}))
    await Promise.resolve()
    expect(posted.at(-1)).toMatchObject({
      method: "ui/notifications/initialized",
    })
  })

  it("rejects the session id when the host refuses the handshake", async () => {
    const { win, posted, fromHost } = fakeWindow()
    const host = connectToMcpViewHost(win)

    fromHost({ jsonrpc: "2.0", id: 1, error: { message: "unsupported" } })

    await expect(host.sessionId).rejects.toThrow(
      "The host did not accept the view: unsupported"
    )
    expect(posted.map(message => message.method)).not.toContain(
      "ui/notifications/initialized"
    )
  })

  it("settles the session id from the tool input", async () => {
    const { win, fromHost } = fakeWindow()
    const host = connectToMcpViewHost(win)

    fromHost({
      jsonrpc: "2.0",
      method: "ui/notifications/tool-input",
      params: { arguments: { session_id: "s_9" } },
    })

    await expect(host.sessionId).resolves.toBe("s_9")
  })

  it("calls a tool through the host and returns its JSON text", async () => {
    const { win, posted, fromHost } = fakeWindow()
    const host = connectToMcpViewHost(win)

    const call = host.callTool("view_load", { session_id: "s" })
    expect(posted.at(-1)).toMatchObject({
      method: "tools/call",
      params: { name: "view_load", arguments: { session_id: "s" } },
    })
    fromHost(
      result(lastId(posted), {
        content: [{ type: "text", text: '{"state":"live"}' }],
      })
    )

    await expect(call).resolves.toEqual({ state: "live" })
  })

  it("rejects with the tool's error code", async () => {
    const { win, posted, fromHost } = fakeWindow()
    const host = connectToMcpViewHost(win)

    const call = host.callTool("view_media", {})
    fromHost(
      result(lastId(posted), {
        isError: true,
        content: [
          {
            type: "text",
            text: '{"error":{"code":"session_busy","message":"busy"}}',
          },
        ],
      })
    )

    await expect(call).rejects.toMatchObject({
      name: "McpToolError",
      code: "session_busy",
      message: "busy",
    })
    await expect(call).rejects.toBeInstanceOf(McpToolError)
  })

  it.each([
    [
      "plain text",
      { content: [{ type: "text", text: "Tool not found" }] },
      "Tool not found",
    ],
    ["no content", {}, "The tool failed."],
  ])(
    "rejects an error result with %s as a tool error",
    async (_, extra, message) => {
      const { win, posted, fromHost } = fakeWindow()
      const host = connectToMcpViewHost(win)

      const call = host.callTool("view_load", {})
      fromHost(result(lastId(posted), { isError: true, ...extra }))

      await expect(call).rejects.toMatchObject({
        name: "McpToolError",
        code: "unknown",
        message,
      })
    }
  )

  it("fails a call the host never answers", async () => {
    vi.useFakeTimers()
    try {
      const { win, posted, fromHost } = fakeWindow()
      const host = connectToMcpViewHost(win)
      const call = host.callTool("view_load", {})
      const id = lastId(posted)
      const failure = call.catch((error: unknown) => error)

      await vi.advanceTimersByTimeAsync(60_000)

      expect(await failure).toMatchObject({
        message: "The host did not answer tools/call.",
      })
      // A late answer is ignored.
      fromHost(result(id, { content: [{ type: "text", text: "{}" }] }))
      await expect(call).rejects.not.toBeInstanceOf(McpToolError)
    } finally {
      vi.useRealTimers()
    }
  })

  describe("onSessionEnded", () => {
    const unknownSession = (id: number): object =>
      result(id, {
        isError: true,
        content: [
          {
            type: "text",
            text: '{"error":{"code":"unknown_session","message":"gone"}}',
          },
        ],
      })

    it("notifies a listener once when a call finds the session gone", async () => {
      const { win, posted, fromHost } = fakeWindow()
      const host = connectToMcpViewHost(win)
      const listener = vi.fn()
      host.onSessionEnded(listener)

      for (let i = 0; i < 2; i++) {
        const call = host.callTool("view_load", {})
        fromHost(unknownSession(lastId(posted)))
        await expect(call).rejects.toBeInstanceOf(McpToolError)
      }

      expect(listener).toHaveBeenCalledTimes(1)
    })

    it("notifies a listener that arrives after the session ended", async () => {
      const { win, posted, fromHost } = fakeWindow()
      const host = connectToMcpViewHost(win)
      const call = host.callTool("view_load", {})
      fromHost(unknownSession(lastId(posted)))
      await expect(call).rejects.toBeInstanceOf(McpToolError)

      const listener = vi.fn()
      host.onSessionEnded(listener)

      expect(listener).toHaveBeenCalledTimes(1)
    })

    it("ignores other tool errors", async () => {
      const { win, posted, fromHost } = fakeWindow()
      const host = connectToMcpViewHost(win)
      const listener = vi.fn()
      host.onSessionEnded(listener)

      const call = host.callTool("view_media", {})
      fromHost(
        result(lastId(posted), {
          isError: true,
          content: [
            {
              type: "text",
              text: '{"error":{"code":"session_busy","message":"busy"}}',
            },
          ],
        })
      )
      await expect(call).rejects.toBeInstanceOf(McpToolError)

      expect(listener).not.toHaveBeenCalled()
    })
  })

  it("rejects a call the host answers with an error", async () => {
    const { win, posted, fromHost } = fakeWindow()
    const host = connectToMcpViewHost(win)

    const call = host.callTool("view_load", {})
    fromHost({
      jsonrpc: "2.0",
      id: lastId(posted),
      error: { message: "no" },
    })

    await expect(call).rejects.toThrow("no")
  })

  it("tells the host the height of the content", () => {
    const { win, posted } = fakeWindow()
    const host = connectToMcpViewHost(win)

    host.notifySizeChanged(320)

    expect(posted.at(-1)).toMatchObject({
      method: "ui/notifications/size-changed",
      params: { height: 320 },
    })
    expect(posted.at(-1)).not.toHaveProperty("id")
  })

  it("answers a request from the host, such as a ping", () => {
    const { win, posted, fromHost } = fakeWindow()
    connectToMcpViewHost(win)

    fromHost({ jsonrpc: "2.0", id: "ping-1", method: "ping" })

    expect(posted.at(-1)).toEqual({ jsonrpc: "2.0", id: "ping-1", result: {} })
  })

  it("ignores messages that did not come from the host", async () => {
    const { win, posted, fromHost } = fakeWindow()
    const host = connectToMcpViewHost(win)
    const call = host.callTool("view_load", {})
    const id = lastId(posted)

    fromHost(result(id, { content: [{ type: "text", text: "{}" }] }), {})
    fromHost({ not: "jsonrpc" })
    const settled = vi.fn()
    void call.then(settled, settled)
    await Promise.resolve()

    expect(settled).not.toHaveBeenCalled()
  })

  it("stops listening and fails pending calls when closed", async () => {
    const { win, listeners, fromHost } = fakeWindow()
    const host = connectToMcpViewHost(win)
    fromHost(result(1, {}))
    const call = host.callTool("view_load", {})

    host.close()

    expect(listeners.size).toBe(0)
    await expect(call).rejects.toThrow("The view closed.")
    await expect(host.sessionId).rejects.toThrow("The view closed.")
  })

  it("keeps the session id after close once the host sent it", async () => {
    const { win, fromHost } = fakeWindow()
    const host = connectToMcpViewHost(win)
    fromHost({
      jsonrpc: "2.0",
      method: "ui/notifications/tool-input",
      params: { arguments: { session_id: "s_9" } },
    })

    host.close()

    await expect(host.sessionId).resolves.toBe("s_9")
  })
})

describe("registerMcpViewHost", () => {
  it("holds the host for the connection manager until cleared", () => {
    const { win } = fakeWindow()
    const host = connectToMcpViewHost(win)

    registerMcpViewHost(host)
    expect(getRegisteredMcpViewHost()).toBe(host)
    registerMcpViewHost(undefined)
    expect(getRegisteredMcpViewHost()).toBeUndefined()
  })
})
