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

import { getLogger } from "loglevel"

const LOG = getLogger("McpViewHost")

/**
 * The view's side of an MCP Apps host: the JSON-RPC conversation over
 * `postMessage` that lets the view call the MCP server's tools through the
 * host.
 */

/** A tool the MCP server refused, with the `code` of its `error`. */
export class McpToolError extends Error {
  public readonly code: string

  public constructor(code: string, message: string) {
    super(message)
    this.name = "McpToolError"
    this.code = code
  }
}

export interface McpViewHost {
  /**
   * The `session_id` the host passed to the tool call that the view shows.
   * It settles when the host sends that tool call's input, and rejects when
   * the host does not accept the view.
   */
  readonly sessionId: Promise<string>

  /**
   * Call a tool of the MCP server through the host and return its JSON text.
   * Rejects with `McpToolError` when the tool answers with an error, and with
   * a plain `Error` when the call itself fails.
   */
  callTool(name: string, args: Record<string, unknown>): Promise<unknown>

  /** Tell the host how tall the view's content is, in pixels. */
  notifySizeChanged(height: number): void

  /**
   * Call `listener` once, as soon as a tool call finds that the session no
   * longer exists, or at once if one already has.
   */
  onSessionEnded(listener: () => void): void

  /** Stop listening to the host. */
  close(): void
}

interface JsonRpcMessage {
  jsonrpc?: string
  id?: number | string
  method?: string
  params?: Record<string, unknown>
  result?: unknown
  error?: { message?: string }
}

interface PendingRequest {
  resolve: (result: unknown) => void
  reject: (error: Error) => void
}

interface ToolResult {
  isError?: boolean
  content?: { type: string; text?: string }[]
}

let registeredHost: McpViewHost | undefined

/**
 * Make the view's host the one the app's `ConnectionManager` connects through,
 * in place of a WebSocket. The view's entry point calls this before it renders
 * the app.
 */
export function registerMcpViewHost(host: McpViewHost | undefined): void {
  registeredHost = host
}

/** The host of the view the app runs in, if it runs in one. */
export function getRegisteredMcpViewHost(): McpViewHost | undefined {
  return registeredHost
}

const PROTOCOL_VERSION = "2026-01-26"

/**
 * How long a request waits for the host's answer. A host that dropped one
 * would otherwise leave the view loading forever, and a failed call is retried.
 */
const REQUEST_TIMEOUT_MS = 60_000

function parseJson<T>(text: string): T | null {
  try {
    return JSON.parse(text) as T
  } catch {
    return null
  }
}

/**
 * Connect to the host that embeds the view, which is the parent window.
 * Starts the MCP Apps handshake right away.
 */
export function connectToMcpViewHost(win: Window = window): McpViewHost {
  const host = win.parent
  const pending = new Map<number, PendingRequest>()
  let nextId = 1
  let closed = false
  let sessionEnded = false
  const sessionEndedListeners: (() => void)[] = []
  let resolveSessionId: (sessionId: string) => void = () => {}
  let rejectSessionId: (error: Error) => void = () => {}
  const sessionId = new Promise<string>((resolve, reject) => {
    resolveSessionId = resolve
    rejectSessionId = reject
  })
  // Nothing awaits the session id of a view that is not connected yet.
  sessionId.catch(() => {})

  const post = (message: JsonRpcMessage): void => {
    host.postMessage({ jsonrpc: "2.0", ...message }, "*")
  }

  const request = (
    method: string,
    params: Record<string, unknown>
  ): Promise<unknown> =>
    new Promise((resolve, reject) => {
      const id = nextId++
      // eslint-disable-next-line no-restricted-globals -- Not a React timer.
      const timeout = setTimeout(() => {
        pending.delete(id)
        reject(new Error(`The host did not answer ${method}.`))
      }, REQUEST_TIMEOUT_MS)
      pending.set(id, {
        resolve: result => {
          clearTimeout(timeout)
          resolve(result)
        },
        reject: error => {
          clearTimeout(timeout)
          reject(error)
        },
      })
      post({ id, method, params })
    })

  const onHostMessage = (event: MessageEvent): void => {
    if (event.source !== host) {
      return
    }
    const message = event.data as JsonRpcMessage | null
    if (message?.jsonrpc !== "2.0") {
      return
    }

    if (message.method === undefined) {
      // The answer to one of our requests.
      const entry =
        typeof message.id === "number" ? pending.get(message.id) : undefined
      if (entry === undefined) {
        return
      }
      pending.delete(message.id as number)
      if (message.error) {
        entry.reject(new Error(message.error.message ?? "The host refused."))
      } else {
        entry.resolve(message.result)
      }
      return
    }

    if (message.id !== undefined) {
      // A request from the host, such as a ping or the teardown.
      post({ id: message.id, result: {} })
      return
    }

    if (message.method === "ui/notifications/tool-input") {
      const args = message.params?.arguments as
        | Record<string, unknown>
        | undefined
      if (typeof args?.session_id === "string") {
        resolveSessionId(args.session_id)
      }
    }
  }

  win.addEventListener("message", onHostMessage)

  const handshake = async (): Promise<void> => {
    try {
      await request("ui/initialize", {
        protocolVersion: PROTOCOL_VERSION,
        appInfo: { name: "streamlit-view", version: "0" },
        appCapabilities: {},
      })
      post({ method: "ui/notifications/initialized", params: {} })
    } catch (error) {
      if (!closed) {
        LOG.error("The host did not accept the view:", error)
      }
      rejectSessionId(
        new Error(
          `The host did not accept the view: ${error instanceof Error ? error.message : String(error)}`
        )
      )
    }
  }
  void handshake()

  return {
    sessionId,
    async callTool(name, args) {
      const result = (await request("tools/call", {
        name,
        arguments: args,
      })) as ToolResult | null | undefined
      const text = result?.content?.[0]?.text ?? "null"
      if (result?.isError === true) {
        // A host or framework can refuse a call with plain text, not JSON.
        const error = parseJson<{
          error?: { code?: string; message?: string }
        }>(text)?.error
        if (error?.code === "unknown_session" && !sessionEnded) {
          sessionEnded = true
          sessionEndedListeners.splice(0).forEach(listener => listener())
        }
        throw new McpToolError(
          error?.code ?? "unknown",
          error?.message ?? (text === "null" ? "The tool failed." : text)
        )
      }
      return JSON.parse(text) as unknown
    },
    onSessionEnded(listener) {
      if (sessionEnded) {
        listener()
      } else {
        sessionEndedListeners.push(listener)
      }
    },
    notifySizeChanged(height) {
      post({ method: "ui/notifications/size-changed", params: { height } })
    },
    close() {
      closed = true
      win.removeEventListener("message", onHostMessage)
      pending.forEach(entry => entry.reject(new Error("The view closed.")))
      pending.clear()
      rejectSessionId(new Error("The view closed."))
    },
  }
}
