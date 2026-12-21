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

import { type BackMsg, ForwardMsg } from "@streamlit/protobuf"

import { ConnectionState } from "./ConnectionState"
import { McpToolError, type McpViewHost } from "./McpViewHost"
import type { ErrorDetails, OnConnectionStateChange, OnMessage } from "./types"

const LOG = getLogger("McpBridgeConnection")

const MIN_RETRY_DELAY_MS = 1000
const MAX_RETRY_DELAY_MS = 10_000

/**
 * How many `view_load` calls in a row the host may fail before the bridge
 * gives up. The waits between them are 1, 2, 4 and 8 seconds.
 */
const MAX_CONSECUTIVE_FAILURES = 5

/**
 * The base URI the app sees in a view. The app needs one to build the paths it
 * sends, but a view has no server address: the host is the only way out. The
 * reserved `.invalid` domain makes a request that strays there fail at once.
 */
export const VIEW_BASE_URI = new URL("http://streamlit-view.invalid/")

interface LoadResult {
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
 * `view_load` tool calls made through the host. The view is a snapshot of the
 * session when it opened, so it receives nothing after those messages, and it
 * is read-only, so nothing the app sends reaches the session.
 */
export class McpBridgeConnection {
  private readonly props: Props

  private connectionState: ConnectionState = ConnectionState.INITIAL

  private stopped = false

  public constructor(props: Props) {
    this.props = props
    void this.receive()
  }

  /**
   * Drop a message. The user cannot change the app in a view, so the app
   * disables its widgets, and what it still sends, such as a keyboard
   * shortcut's rerun, must not run anything in the session.
   */
  public sendMessage(_msg: BackMsg): void {
    // Read-only.
  }

  public getBaseUriParts(): URL {
    return VIEW_BASE_URI
  }

  public disconnect(): void {
    this.stopped = true
    this.setState(ConnectionState.DISCONNECTED_FOREVER)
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

  /** Load the session's messages, a result at a time, until the last. */
  private async receive(): Promise<void> {
    this.setState(ConnectionState.CONNECTING)
    let sessionId: string
    try {
      sessionId = await this.props.host.sessionId
    } catch (error) {
      if (!this.stopped) {
        this.setState(ConnectionState.DISCONNECTED_FOREVER, {
          message: error instanceof Error ? error.message : String(error),
        })
      }
      return
    }
    let cursor: string | null = null
    let failures = 0

    while (!this.stopped) {
      let load: LoadResult
      try {
        load = (await this.props.host.callTool("view_load", {
          session_id: sessionId,
          ...(cursor === null ? {} : { cursor }),
        })) as LoadResult
      } catch (error) {
        // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition -- disconnect() sets this during the await
        if (this.stopped) {
          return
        }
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
        if (failures >= MAX_CONSECUTIVE_FAILURES) {
          // A result the host keeps refusing, such as one over its size
          // limit, would otherwise leave the view loading forever.
          this.setState(ConnectionState.DISCONNECTED_FOREVER, {
            message: error instanceof Error ? error.message : String(error),
          })
          return
        }
        LOG.warn("view_load failed, retrying:", error)
        this.setState(ConnectionState.CONNECTING)
        await sleep(retryDelay(failures))
        continue
      }
      // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition -- disconnect() sets this during the await
      if (this.stopped) {
        return
      }
      failures = 0

      try {
        for (const encoded of load.messages) {
          this.props.onMessage(ForwardMsg.decode(fromBase64(encoded)), {
            byteLength: encoded.length,
          })
        }
      } catch (error) {
        this.setState(ConnectionState.DISCONNECTED_FOREVER, {
          message: error instanceof Error ? error.message : String(error),
        })
        return
      }
      if (load.cursor === null) {
        // Connected once the whole snapshot is delivered, so the app knows
        // the session's run already happened and does not start one of its
        // own.
        this.setState(ConnectionState.CONNECTED)
        return
      }
      cursor = load.cursor
    }
  }
}
