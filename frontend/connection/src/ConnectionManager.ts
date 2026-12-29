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

import type { BackMsg } from "@streamlit/protobuf"

import { ConnectionState } from "./ConnectionState"
import { MAX_RETRIES_BEFORE_CLIENT_ERROR } from "./constants"
import { McpBridgeConnection } from "./McpBridgeConnection"
import { getRegisteredMcpViewHost } from "./McpViewHost"
import { establishStaticConnection } from "./StaticConnection"
import type {
  ErrorDetails,
  IHostConfigProperties,
  OnMessage,
  StreamlitEndpoints,
} from "./types"
import { getPossibleBaseUris, isHostConfigBypassEnabled } from "./utils"
import { WebsocketConnection } from "./WebsocketConnection"

const LOG = getLogger("ConnectionManager")

interface Props {
  /** The app's SessionInfo instance */
  getLastSessionId: () => string | undefined

  /** The app's StreamlitEndpoints instance */
  endpoints: StreamlitEndpoints

  /**
   * Function to be called when we receive a message from the server.
   */
  onMessage: OnMessage

  /**
   * Function to be called when the connection errors out.
   */
  onConnectionError: (errNode: ErrorDetails) => void

  /**
   * Called when our ConnectionState is changed.
   */
  connectionStateChanged: (connectionState: ConnectionState) => void

  /**
   * Function to get the auth token set by the host of this app (if in a
   * relevant deployment scenario).
   */
  claimHostAuthToken: () => Promise<string | undefined>

  /**
   * Function to clear the withHostCommunication hoc's auth token. This should
   * be called after the promise returned by claimHostAuthToken successfully
   * resolves.
   */
  resetHostAuthToken: () => void

  /**
   * Sends message to host when websocket connection errors encountered to
   * inform where/why the error occurred.
   */
  sendClientError: (
    error: string | number,
    message: string,
    source: string
  ) => void

  /**
   * Function to set the host config for this app (if in a relevant deployment
   * scenario).
   */
  onHostConfigResp: (resp: IHostConfigProperties) => void
}

/**
 * Manages our connection to the Server.
 */
export class ConnectionManager {
  private readonly props: Props

  private websocketConnection?: WebsocketConnection | null

  /** The connection of an MCP Apps view, which has no WebSocket. */
  private mcpBridgeConnection?: McpBridgeConnection

  private connectionState: ConnectionState = ConnectionState.INITIAL

  /**
   * Timeout ID for the heartbeat ack timeout. If we don't receive an ack
   * within the timeout specified by the host after sending a heartbeat, we
   * consider the connection unhealthy. The presence of this timeout ID also
   * indicates that we're currently awaiting a heartbeat ack.
   */
  private heartbeatAckTimeoutId?: ReturnType<typeof setTimeout>

  constructor(props: Props) {
    this.props = props

    // This method returns a promise, but we don't care about its result.
    void this.connect()
  }

  /**
   * Indicates whether we're connected to the server.
   */
  public isConnected(): boolean {
    return this.connectionState === ConnectionState.CONNECTED
  }

  /**
   * Return the BaseUriParts for the server we're connected to,
   * if we are connected to a server.
   */
  public getBaseUriParts(): URL | undefined {
    if (this.mcpBridgeConnection) {
      return this.mcpBridgeConnection.getBaseUriParts()
    }
    if (this.websocketConnection instanceof WebsocketConnection) {
      return this.websocketConnection.getBaseUriParts()
    }
    return undefined
  }

  /** Whether the user cannot change the app through this connection. */
  public isReadOnly(): boolean {
    return this.mcpBridgeConnection !== undefined
  }

  public sendMessage(obj: BackMsg): void {
    if (this.mcpBridgeConnection) {
      this.mcpBridgeConnection.sendMessage(obj)
      return
    }
    if (
      this.websocketConnection instanceof WebsocketConnection &&
      this.isConnected()
    ) {
      this.websocketConnection.sendMessage(obj)
    } else {
      // Don't need to make a big deal out of this. Just print to console.
      LOG.error(
        `Cannot send message when server is disconnected: ${obj.type ?? "unknown"}`
      )
    }
  }

  /**
   * Tell the message cache that a run finished. It expires old entries and
   * removes expired ones that no pending rerun request can still reference.
   */
  public incrementMessageCacheRunCount(
    maxMessageAge: number,
    fragmentIdsThisRun: string[],
    finishedRequestId: number
  ): void {
    // StaticConnection does not use a MessageCache.
    if (this.websocketConnection instanceof WebsocketConnection) {
      this.websocketConnection.incrementMessageCacheRunCount(
        maxMessageAge,
        fragmentIdsThisRun,
        finishedRequestId
      )
    }
  }

  /**
   * Return the hashes of cached messages to send with the given rerun request.
   * The cache keeps these messages at least until that request is finished.
   */
  public advertiseMessageHashes(rerunRequestId: number): string[] {
    // StaticConnection does not use a MessageCache.
    if (this.websocketConnection instanceof WebsocketConnection) {
      return this.websocketConnection.advertiseMessageHashes(rerunRequestId)
    }
    return []
  }

  /**
   * Checks query params to determine if static notebook Id has been passed.
   * If so, returns the Id.
   */
  private checkStaticConnection(): string | null {
    const queryParams = new URLSearchParams(document.location.search)
    return queryParams.get("staticAppId")
  }

  /**
   * Establish either a WebsocketConnection or StaticConnection
   * based on query params.
   */
  private async connect(): Promise<void> {
    const mcpViewHost = getRegisteredMcpViewHost()
    const staticAppId = this.checkStaticConnection()

    if (mcpViewHost) {
      this.mcpBridgeConnection = new McpBridgeConnection({
        host: mcpViewHost,
        onMessage: this.props.onMessage,
        onConnectionStateChange: this.setConnectionState,
        onConnectionError: this.props.onConnectionError,
      })
    } else if (staticAppId) {
      // Establish a static connection
      // eslint-disable-next-line @typescript-eslint/no-floating-promises -- TODO: Fix this
      establishStaticConnection(
        staticAppId,
        this.setConnectionState,
        this.props.onMessage,
        this.props.onConnectionError,
        this.props.endpoints
      )
      // Static apps are not connected to server, so saving the
      // connection is unnecessary.
      this.websocketConnection = null
    } else {
      // Establish a websocket connection
      try {
        // eslint-disable-next-line @typescript-eslint/await-thenable -- TODO: Fix this
        this.websocketConnection = await this.connectToRunningServer()
      } catch (e) {
        // eslint-disable-next-line @typescript-eslint/restrict-template-expressions -- TODO: Fix this
        const err = e instanceof Error ? e : new Error(`${e}`)
        LOG.error(`Client Error: Websocket connection - ${err.message}`)
        this.props.sendClientError(
          "Failed to establish websocket connection",
          err.message,
          "Connection Manager"
        )
        this.setConnectionState(ConnectionState.DISCONNECTED_FOREVER, {
          message: err.message,
        })
      }
    }
  }

  disconnect(): void {
    this.clearHeartbeatAckTimeout()
    this.mcpBridgeConnection?.disconnect()
    this.websocketConnection?.disconnect()
  }

  /**
   * Called when a heartbeat is sent to the server.
   * @param ackTimeoutMilliseconds - If non-zero, starts a timeout expecting a
   *   heartbeat_ack from the server within the specified milliseconds. If the
   *   ack is not received in time, the frontend will attempt to reconnect.
   *   This allows hosts to opt-in to connection health monitoring and configure
   *   the timeout.
   */
  public onHeartbeatSent(ackTimeoutMilliseconds: number): void {
    this.clearHeartbeatAckTimeout()

    if (!ackTimeoutMilliseconds) {
      return
    }

    // eslint-disable-next-line no-restricted-globals -- Non-React connection health checks require a raw timeout.
    this.heartbeatAckTimeoutId = setTimeout(() => {
      LOG.warn(
        "Heartbeat ack not received within timeout, connection may be unhealthy"
      )
      this.heartbeatAckTimeoutId = undefined

      // Only attempt reconnect if we're currently connected. The reconnect()
      // call will close the current connection and transition to PINGING_SERVER
      // to attempt to re-establish the connection.
      if (this.isConnected()) {
        this.reconnect()
      }
    }, ackTimeoutMilliseconds)
  }

  /**
   * Close the current connection and attempt to reconnect.
   * This is used when we detect a connection issue (e.g., heartbeat timeout)
   * but want to try to re-establish the connection rather than permanently
   * disconnecting.
   */
  private reconnect(): void {
    this.clearHeartbeatAckTimeout()
    this.websocketConnection?.reconnect()
  }

  /**
   * Called when a heartbeat ack is received from the server.
   * Clears the pending timeout.
   */
  public onHeartbeatAckReceived(): void {
    this.clearHeartbeatAckTimeout()
  }

  /**
   * Clears the heartbeat ack timeout if one is pending.
   */
  private clearHeartbeatAckTimeout(): void {
    if (this.heartbeatAckTimeoutId !== undefined) {
      clearTimeout(this.heartbeatAckTimeoutId)
      this.heartbeatAckTimeoutId = undefined
    }
  }

  private readonly setConnectionState = (
    connectionState: ConnectionState,
    errMsg?: ErrorDetails
  ): void => {
    if (this.connectionState !== connectionState) {
      // When leaving CONNECTED state, clear any pending heartbeat timeout to
      // prevent stale timeouts from firing and logging misleading messages.
      if (
        this.connectionState === ConnectionState.CONNECTED &&
        connectionState !== ConnectionState.CONNECTED
      ) {
        this.clearHeartbeatAckTimeout()
      }

      this.connectionState = connectionState
      this.props.connectionStateChanged(connectionState)
    }

    if (errMsg) {
      this.props.onConnectionError(errMsg)
    }
  }

  private readonly showRetryError = (
    totalRetries: number,
    latestError: ErrorDetails,
    // The last argument of this function is unused and exists because the
    // WebsocketConnection.OnRetry type allows a third argument to be set to be
    // used in tests.
    _retryTimeout: number
  ): void => {
    if (totalRetries >= MAX_RETRIES_BEFORE_CLIENT_ERROR) {
      this.props.onConnectionError(latestError)
    }
  }

  private connectToRunningServer(): WebsocketConnection {
    const baseUriPartsList = getPossibleBaseUris()
    const enableBypass = isHostConfigBypassEnabled()
    return new WebsocketConnection({
      getLastSessionId: this.props.getLastSessionId,
      endpoints: this.props.endpoints,
      baseUriPartsList,
      onMessage: this.props.onMessage,
      onConnectionStateChange: this.setConnectionState,
      onRetry: this.showRetryError,
      claimHostAuthToken: this.props.claimHostAuthToken,
      resetHostAuthToken: this.props.resetHostAuthToken,
      sendClientError: this.props.sendClientError,
      onHostConfigResp: this.props.onHostConfigResp,
      enableBypass,
    })
  }
}
