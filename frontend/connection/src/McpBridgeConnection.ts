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

import { BackMsg, ForwardMsg } from "@streamlit/protobuf"

import { ConnectionState } from "./ConnectionState"
import { McpToolError, type McpViewHost } from "./McpViewHost"
import type { ErrorDetails, OnConnectionStateChange, OnMessage } from "./types"

const LOG = getLogger("McpBridgeConnection")

/** How long to wait before retrying a `view_send` the session refused as busy. */
export const BUSY_RETRY_DELAY_MS = 300
const MIN_RETRY_DELAY_MS = 1000
const MAX_RETRY_DELAY_MS = 10_000

/**
 * The base URI the app sees in a view. The app needs one to build the paths it
 * sends, but a view has no server address: the host is the only way out. The
 * reserved `.invalid` domain makes a request that strays there fail at once.
 */
export const VIEW_BASE_URI = new URL("http://streamlit-view.invalid/")

interface PollResult {
  state: "live" | "replaced" | "lost"
  cursor: string | null
  messages: string[]
}

interface Props {
  host: McpViewHost
  onMessage: OnMessage
  onConnectionStateChange: OnConnectionStateChange
  onConnectionError: (error: ErrorDetails) => void
}

function fromBase64(encoded: string): Uint8Array {
  const binary = atob(encoded)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i)
  }
  return bytes
}

function toBase64(bytes: Uint8Array): string {
  let binary = ""
  // In chunks, so a large message doesn't overflow the argument list.
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  }
  return btoa(binary)
}

function retryDelay(failures: number): number {
  return Math.min(MIN_RETRY_DELAY_MS * 2 ** (failures - 1), MAX_RETRY_DELAY_MS)
}

const sleep = (ms: number): Promise<void> =>
  new Promise(resolve => {
    // eslint-disable-next-line no-restricted-globals -- A non-React retry delay.
    setTimeout(resolve, ms)
  })

/**
 * The connection of a view that an MCP host shows, in place of the
 * `WebsocketConnection` of a browser tab.
 *
 * It holds no protocol of its own: the server's messages arrive through
 * repeated `view_poll` tool calls, and the user's through `view_send`, both
 * made through the host. The app on top does not know the difference.
 */
export class McpBridgeConnection {
  private readonly props: Props

  private connectionState: ConnectionState = ConnectionState.INITIAL

  private stopped = false

  private readonly queue: BackMsg[] = []

  private sending = false

  public constructor(props: Props) {
    this.props = props
    void this.receive()
  }

  /**
   * Queue a message for the session. Messages go one at a time and in order.
   */
  public sendMessage(msg: BackMsg): void {
    const last = this.queue.at(-1)
    if (msg.type === "rerunScript" && last?.type === "rerunScript") {
      // A rerun carries the full widget state, so it replaces a rerun that has
      // not been sent. Another type between them would be reordered, so only
      // a rerun right behind this one is replaced.
      this.queue[this.queue.length - 1] = msg
    } else {
      this.queue.push(msg)
    }
    void this.send()
  }

  public getBaseUriParts(): URL {
    return VIEW_BASE_URI
  }

  public disconnect(): void {
    this.stopped = true
  }

  private setState(state: ConnectionState, error?: ErrorDetails): void {
    if (state !== this.connectionState) {
      this.connectionState = state
      this.props.onConnectionStateChange(state)
    }
    if (error) {
      this.props.onConnectionError(error)
    }
  }

  /** Follow the session until the view ends, or the session does. */
  private async receive(): Promise<void> {
    this.setState(ConnectionState.CONNECTING)
    const sessionId = await this.props.host.sessionId
    let cursor: string | null = null
    let failures = 0

    while (!this.stopped) {
      let poll: PollResult
      try {
        poll = (await this.props.host.callTool("view_poll", {
          session_id: sessionId,
          ...(cursor === null ? {} : { cursor }),
        })) as PollResult
      } catch (error) {
        if (error instanceof McpToolError) {
          // The view tells the user that the session ended, which the host
          // notices from this very call, so no error is reported for it.
          this.setState(
            ConnectionState.DISCONNECTED_FOREVER,
            error.code === "unknown_session"
              ? undefined
              : { message: error.message }
          )
          return
        }
        failures += 1
        LOG.warn("view_poll failed, retrying:", error)
        this.setState(ConnectionState.CONNECTING)
        await sleep(retryDelay(failures))
        continue
      }
      failures = 0

      if (poll.state === "replaced") {
        this.setState(ConnectionState.DISCONNECTED_FOREVER, {
          message: "This view moved to a newer one.",
        })
        return
      }
      if (poll.state === "lost") {
        // The session no longer holds what this view missed. Starting over
        // replays the session, which the app takes as a fresh run.
        cursor = null
        continue
      }

      cursor = poll.cursor
      for (const encoded of poll.messages) {
        this.props.onMessage(ForwardMsg.decode(fromBase64(encoded)), {
          byteLength: encoded.length,
        })
      }
      // Connected once the first replay is delivered, so the app knows the
      // session's run already happened and does not start one of its own.
      this.setState(ConnectionState.CONNECTED)
    }
  }

  private async send(): Promise<void> {
    if (this.sending) {
      return
    }
    this.sending = true
    try {
      const sessionId = await this.props.host.sessionId
      let next = this.queue.shift()
      while (next !== undefined && !this.stopped) {
        await this.deliver(sessionId, next)
        next = this.queue.shift()
      }
    } finally {
      this.sending = false
    }
  }

  /** Send one message, retrying until it gets through or cannot. */
  private async deliver(sessionId: string, msg: BackMsg): Promise<void> {
    const message = toBase64(BackMsg.encode(msg).finish())
    let failures = 0
    while (!this.stopped) {
      try {
        await this.props.host.callTool("view_send", {
          session_id: sessionId,
          message,
        })
        return
      } catch (error) {
        if (!(error instanceof McpToolError)) {
          failures += 1
          LOG.warn("view_send failed, retrying:", error)
          await sleep(retryDelay(failures))
        } else if (error.code === "session_busy") {
          // The model's `interact` call is running. Try again soon.
          await sleep(BUSY_RETRY_DELAY_MS)
        } else {
          LOG.error(`view_send refused a message: ${error.message}`)
          return
        }
      }
      if (
        msg.type === "rerunScript" &&
        this.queue[0]?.type === "rerunScript"
      ) {
        // A newer rerun replaces one that has not got through.
        return
      }
    }
  }
}
