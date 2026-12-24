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

// Read the current mock config after each reset or test override.
vi.mock("@streamlit/utils", async () => {
  const actual = await vi.importActual("@streamlit/utils")
  return {
    ...actual,
    get StreamlitConfig() {
      return globalThis.__mockStreamlitConfig
    },
  }
})

// Delegates to the real implementation so tests can override single calls to
// simulate ping failures that the real retry loop never produces.
vi.mock("./DoInitPings", async importOriginal => {
  const actual = await importOriginal<typeof DoInitPingsModule>()
  return { ...actual, doInitPings: vi.fn(actual.doInitPings) }
})

import { getLogger } from "loglevel"
import type { MockInstance } from "vitest"
import { default as WS } from "vitest-websocket-mock"

import { BackMsg, ForwardMsg } from "@streamlit/protobuf"

import { ConnectionState } from "./ConnectionState"
import {
  CORS_ERROR_MESSAGE_DOCUMENTATION_LINK,
  MAX_RETRIES_BEFORE_CLIENT_ERROR,
  PING_MINIMUM_RETRY_PERIOD_MS,
  RECONNECT_BASE_RETRY_PERIOD_MS,
  RECONNECT_MAXIMUM_RETRY_PERIOD_MS,
  RECONNECT_MINIMUM_RETRY_PERIOD_MS,
  WEBSOCKET_TIMEOUT_MS,
} from "./constants"
import { doInitPings, PingCancelledError } from "./DoInitPings"
import type * as DoInitPingsModule from "./DoInitPings"
import { mockEndpoints } from "./testUtils"
import type { ErrorDetails, Event as FsmEvent, OnRetry } from "./types"
import { MISSING_WEBSOCKET_CLOSE_REASON } from "./websocketCloseDiagnostics"
import { type Args, WebsocketConnection } from "./WebsocketConnection"

beforeEach(() => {
  globalThis.__mockStreamlitConfig = {}
})

const expectedFirstReconnectDelayMs =
  RECONNECT_MINIMUM_RETRY_PERIOD_MS +
  (RECONNECT_BASE_RETRY_PERIOD_MS - RECONNECT_MINIMUM_RETRY_PERIOD_MS) * 0.5

const MOCK_ALLOWED_ORIGINS_CONFIG = {
  allowedOrigins: ["list", "of", "allowed", "origins"],
  useExternalAuthToken: false,
}

const MOCK_HOST_CONFIG_RESPONSE = MOCK_ALLOWED_ORIGINS_CONFIG

const MOCK_HEALTH_RESPONSE = { status: "ok" }

/**
 * Helper to create a successful fetch Response
 */
function createSuccessResponse(data: unknown): Response {
  return new Response(JSON.stringify(data), {
    status: 200,
    statusText: "OK",
    headers: { "Content-Type": "application/json" },
  })
}

/**
 * Helper to create an error fetch Response (non-2xx status)
 */
function createErrorResponse(
  status: number,
  statusText: string,
  data?: unknown
): Response {
  // DoInitPings treats status 0 as "no response", but `new Response()` rejects
  // that status. Use a stand-in so this path can still be tested.
  if (status === 0) {
    return {
      ok: false,
      status: 0,
      statusText,
      json: () => Promise.resolve(data ?? null),
      text: () => Promise.resolve(data ? JSON.stringify(data) : ""),
    } as Response
  }

  return new Response(data ? JSON.stringify(data) : "", {
    status,
    statusText,
    headers: { "Content-Type": "application/json" },
  })
}

/**
 * Helper to create an AbortError (simulates timeout)
 */
function createAbortError(): DOMException {
  return new DOMException("The operation was aborted.", "AbortError")
}

/**
 * Helper to create a network error (TypeError from fetch)
 */
function createNetworkError(message = "Failed to fetch"): TypeError {
  return new TypeError(message)
}

// Sets up fetch mock to fail a specific number of times before succeeding
function setupFetchMockWithFailures(
  retryCount: number,
  errorType: "response" | "network" | "timeout" | "error",
  responseOptions?: { status: number; statusText: string; data?: unknown },
  error?: Error
): typeof fetch {
  const mock = vi.fn<typeof fetch>()

  // Each "totalTries" increment involves cycling through all URIs
  // Each URI requires 2 fetch calls (health + config)
  // So total failed calls needed = retryCount * numUris * 2
  const totalFailedCalls = retryCount * 2 * 2

  for (let i = 0; i < totalFailedCalls; i++) {
    if (errorType === "timeout") {
      mock.mockRejectedValueOnce(createAbortError())
    } else if (errorType === "network") {
      mock.mockRejectedValueOnce(createNetworkError())
    } else if (errorType === "error") {
      mock.mockRejectedValueOnce(error ?? new Error("request setup failed"))
    } else if (responseOptions) {
      mock.mockResolvedValueOnce(
        createErrorResponse(
          responseOptions.status,
          responseOptions.statusText,
          responseOptions.data
        )
      )
    }
  }

  mock.mockResolvedValueOnce(createSuccessResponse(MOCK_HEALTH_RESPONSE))
  mock.mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

  return mock
}

/** Create mock WebsocketConnection arguments */
function createMockArgs(overrides?: Partial<Args>): Args {
  return {
    getLastSessionId: () => undefined,
    endpoints: mockEndpoints(),
    baseUriPartsList: [
      {
        protocol: "http:",
        hostname: "localhost",
        port: "1234",
        pathname: "/",
      } as URL,
    ],
    onMessage: vi.fn(),
    onConnectionStateChange: vi.fn(),
    onRetry: vi.fn(),
    claimHostAuthToken: () => Promise.resolve(undefined),
    resetHostAuthToken: vi.fn(),
    sendClientError: vi.fn(),
    onHostConfigResp: vi.fn(),
    ...overrides,
  }
}

/** Create a robust fetch mock that handles any number of HTTP requests */
function createFetchMock(): typeof fetch {
  let callCount = 0
  const mock = vi
    .fn<typeof fetch>()
    .mockImplementation(
      async (_input: RequestInfo | URL, _init?: RequestInit) => {
        callCount++
        // Alternate between health check (empty string) and host config responses
        return Promise.resolve(
          callCount % 2 === 1
            ? createSuccessResponse({})
            : createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE)
        )
      }
    )
  return mock
}

describe("doInitPings", () => {
  const MOCK_PING_DATA = {
    uri: [
      {
        protocol: "http:",
        hostname: "not.a.real.host",
        port: "3000",
        pathname: "/",
      },
      {
        protocol: "http:",
        hostname: "not.a.real.host",
        port: "3001",
        pathname: "/",
      },
    ] as URL[],
    timeoutMs: 10,
    maxTimeoutMs: 100,
    retryCallback: vi.fn(),
    sendClientError: vi.fn(),
    setAllowedOrigins: vi.fn(),
  }

  let originalFetch: typeof globalThis.fetch

  // Helper function to create retry callbacks that advance timers
  const createTimerAdvancingRetryCallback = (
    originalCallback?: typeof MOCK_PING_DATA.retryCallback
  ): OnRetry => {
    const callback: OnRetry = (totalTries, errorDetails, retryTimeout) => {
      if (originalCallback) {
        originalCallback(totalTries, errorDetails, retryTimeout)
      }
      vi.advanceTimersByTime(retryTimeout)
    }
    return vi.fn(callback)
  }

  beforeEach(() => {
    vi.useFakeTimers()
    originalFetch = globalThis.fetch
    MOCK_PING_DATA.retryCallback = vi.fn()
    MOCK_PING_DATA.setAllowedOrigins = vi.fn()
  })

  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
    globalThis.fetch = originalFetch
    globalThis.__mockStreamlitConfig = {}
    // Restore any spies (e.g. Math.random) so a test that throws before its
    // own restore call can't leak a mocked implementation into later tests.
    vi.restoreAllMocks()
  })

  it("uses fast-path to connect immediately when enableBypass is true", () => {
    const fetchMock = createFetchMock()
    globalThis.fetch = fetchMock

    const args = createMockArgs({ enableBypass: true })
    const ws = new WebsocketConnection(args)

    // Bypass should transition directly to CONNECTING and attempt to
    // create the websocket without waiting for SERVER_PING_SUCCEEDED.
    expect(
      args.onConnectionStateChange as ReturnType<typeof vi.fn>
    ).toHaveBeenCalledWith(ConnectionState.CONNECTING, undefined)

    ws.disconnect()
  })

  it("calls the /_stcore/health endpoint when pinging server", async () => {
    globalThis.fetch = vi
      .fn()
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HEALTH_RESPONSE))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      MOCK_PING_DATA.retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )
    const uriIndex = await promise
    expect(uriIndex).toEqual(0)
    expect(MOCK_PING_DATA.setAllowedOrigins).toHaveBeenCalledWith(
      MOCK_ALLOWED_ORIGINS_CONFIG
    )
  })

  it("makes the host config call using StreamlitConfig.HOST_CONFIG_BASE_URL if set", async () => {
    globalThis.__mockStreamlitConfig.HOST_CONFIG_BASE_URL =
      "https://example.com:1234"
    globalThis.fetch = vi
      .fn()
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HEALTH_RESPONSE))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      MOCK_PING_DATA.retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )
    const uriIndex = await promise
    expect(uriIndex).toEqual(0)
    expect(MOCK_PING_DATA.setAllowedOrigins).toHaveBeenCalledWith(
      MOCK_ALLOWED_ORIGINS_CONFIG
    )
    // Verify the second call was to the custom host config URL
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "https://example.com:1234/_stcore/host-config",
      expect.any(Object)
    )
  })

  it("returns the uri index and sets hostConfig for the first successful ping (0)", async () => {
    globalThis.fetch = vi
      .fn()
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      MOCK_PING_DATA.retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )
    const uriIndex = await promise
    expect(uriIndex).toEqual(0)
    expect(MOCK_PING_DATA.setAllowedOrigins).toHaveBeenCalledWith(
      MOCK_ALLOWED_ORIGINS_CONFIG
    )
  })

  it("returns the uri index and sets hostConfig for the first successful ping (1)", async () => {
    globalThis.fetch = vi
      .fn()
      // First Connection attempt - network error
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt - success
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const retryCallback = createTimerAdvancingRetryCallback()

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    const uriIndex = await promise

    expect(uriIndex).toEqual(1)
    expect(MOCK_PING_DATA.setAllowedOrigins).toHaveBeenCalledWith(
      MOCK_ALLOWED_ORIGINS_CONFIG
    )
  })

  it("retries with the thrown message when onHostConfigResp throws a non-FetchError", async () => {
    const hostConfigFailure = "invalid host config"
    // Two URIs per try; keep throwing through the sendClientError threshold.
    const throwsBeforeSuccess =
      MAX_RETRIES_BEFORE_CLIENT_ERROR * MOCK_PING_DATA.uri.length
    let hostConfigCalls = 0
    const setAllowedOrigins = vi.fn().mockImplementation(() => {
      hostConfigCalls += 1
      if (hostConfigCalls <= throwsBeforeSuccess) {
        // eslint-disable-next-line @typescript-eslint/only-throw-error -- pin String(error) retry text
        throw hostConfigFailure
      }
    })

    globalThis.fetch = createFetchMock()

    const retryCallback = createTimerAdvancingRetryCallback(
      MOCK_PING_DATA.retryCallback
    )
    const sendClientErrorSpy = vi.fn()

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      sendClientErrorSpy,
      setAllowedOrigins
    )

    await vi.runAllTimersAsync()
    await promise

    expect(MOCK_PING_DATA.retryCallback).toHaveBeenCalledWith(
      1,
      expect.objectContaining({ message: hostConfigFailure }),
      expect.anything()
    )
    expect(MOCK_PING_DATA.retryCallback).toHaveBeenCalledWith(
      MAX_RETRIES_BEFORE_CLIENT_ERROR,
      expect.objectContaining({ message: hostConfigFailure }),
      expect.anything()
    )
    expect(sendClientErrorSpy).not.toHaveBeenCalled()
  })

  it("calls retry with the corresponding error message if there was an error", async () => {
    const TEST_ERROR_MESSAGE = "ERROR_MESSAGE"

    globalThis.fetch = vi
      .fn()
      // First Connection attempt - network error with message
      .mockRejectedValueOnce(createNetworkError(TEST_ERROR_MESSAGE))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt - success
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const retryCallback = createTimerAdvancingRetryCallback(
      MOCK_PING_DATA.retryCallback
    )

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise

    expect(MOCK_PING_DATA.retryCallback).toHaveBeenCalledWith(
      1,
      expect.objectContaining({
        message: expect.stringContaining("Streamlit server is not responding"),
      }),
      expect.anything()
    )
  })

  it("calls retry with 'Connection timed out.' when fetch times out (AbortError)", async () => {
    globalThis.fetch = vi
      .fn()
      // First Connection attempt - timeout
      .mockRejectedValueOnce(createAbortError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt - success
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const retryCallback = createTimerAdvancingRetryCallback(
      MOCK_PING_DATA.retryCallback
    )

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise

    expect(MOCK_PING_DATA.retryCallback).toHaveBeenCalledWith(
      1,
      { message: "Connection timed out." },
      expect.anything()
    )
  })

  it("calls retry with 'Streamlit server is not responding. Are you connected to the internet?' when there is a network error", async () => {
    globalThis.fetch = vi
      .fn()
      // First Connection attempt - network error
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt - success
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const retryCallback = createTimerAdvancingRetryCallback(
      MOCK_PING_DATA.retryCallback
    )

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise

    expect(MOCK_PING_DATA.retryCallback).toHaveBeenCalledWith(
      1,
      {
        message:
          "Streamlit server is not responding. Are you connected to the internet?",
      },
      expect.anything()
    )
  })

  it("calls retry with corresponding fragment when there is no response from localhost", async () => {
    const MOCK_PING_DATA_LOCALHOST = {
      ...MOCK_PING_DATA,
      uri: [
        {
          protocol: "http:",
          hostname: "localhost",
          port: "3000",
          pathname: "/",
        },
        {
          protocol: "http:",
          hostname: "localhost",
          port: "3001",
          pathname: "/",
        },
      ] as URL[],
    }

    globalThis.fetch = vi
      .fn()
      // First Connection attempt - network error
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt - success
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const retryCallback = createTimerAdvancingRetryCallback(
      MOCK_PING_DATA_LOCALHOST.retryCallback
    )

    const { promise } = doInitPings(
      MOCK_PING_DATA_LOCALHOST.uri,
      MOCK_PING_DATA_LOCALHOST.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise

    expect(MOCK_PING_DATA_LOCALHOST.retryCallback).toHaveBeenCalledWith(
      1,
      expect.anything(),
      expect.anything()
    )
  })

  it("calls retry with corresponding fragment when the status is 403 (forbidden)", async () => {
    const forbiddenMarkdown = `Cannot connect to Streamlit (HTTP status: 403).

If you are trying to access a Streamlit app running on another server, this could be due to the app's [CORS](${CORS_ERROR_MESSAGE_DOCUMENTATION_LINK}) settings.`

    globalThis.fetch = vi
      .fn()
      // First Connection attempt - 403 error
      .mockResolvedValueOnce(createErrorResponse(403, "Forbidden"))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt - success
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const retryCallback = createTimerAdvancingRetryCallback(
      MOCK_PING_DATA.retryCallback
    )

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise

    expect(MOCK_PING_DATA.retryCallback).toHaveBeenCalledWith(
      1,
      { message: forbiddenMarkdown },
      expect.anything()
    )
  })

  it("calls retry with 'Connection failed with status ...' for any status code other than 0, 403, and 2xx", async () => {
    globalThis.fetch = vi
      .fn()
      // First Connection attempt - 500 error
      .mockResolvedValueOnce(
        createErrorResponse(500, "Internal Server Error", "TEST_DATA")
      )
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt - success
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const retryCallback = createTimerAdvancingRetryCallback(
      MOCK_PING_DATA.retryCallback
    )

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise

    expect(MOCK_PING_DATA.retryCallback).toHaveBeenCalledWith(
      1,
      {
        message: "Connection failed with status 500, and response:",
        codeBlock: "TEST_DATA",
      },
      expect.anything()
    )
  })

  it("calls retry with 'Connection failed with status ...' for any status code other than 0, 403, and 2xx with an object response", async () => {
    const TEST_DATA = { message: "TEST_DATA" }

    globalThis.fetch = vi
      .fn()
      // First Connection attempt - 500 error with object data
      .mockResolvedValueOnce(
        createErrorResponse(500, "Internal Server Error", TEST_DATA)
      )
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt - success
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const retryCallback = createTimerAdvancingRetryCallback(
      MOCK_PING_DATA.retryCallback
    )

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise

    expect(MOCK_PING_DATA.retryCallback).toHaveBeenCalledWith(
      1,
      {
        message: "Connection failed with status 500, and response:",
        codeBlock: JSON.stringify(TEST_DATA, null, 2),
      },
      expect.anything()
    )
  })

  it("calls retry with correct total tries", async () => {
    globalThis.fetch = vi
      .fn()
      // First Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Third Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Fourth Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Fifth Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Final Attempt (to avoid infinite loop)
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const retryCallback = createTimerAdvancingRetryCallback(
      MOCK_PING_DATA.retryCallback
    )

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise

    expect(MOCK_PING_DATA.retryCallback).toHaveBeenCalledTimes(5)
  })

  it("has increasing but capped retry backoff", async () => {
    // Pin Math.random so the backoff jitter is deterministic. The spy is
    // restored in afterEach via vi.restoreAllMocks() so it can't leak into
    // other tests even if an await below throws.
    vi.spyOn(Math, "random").mockReturnValue(0.5)

    globalThis.fetch = vi
      .fn()
      // First Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Third Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Fourth Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Fifth Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Final Attempt (to avoid infinite loop)
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const timeouts: number[] = []
    const retryCallback = (
      _times: number,
      _errorDetails: ErrorDetails,
      timeout: number
    ): void => {
      timeouts.push(timeout)
      // Advance timers to allow the next retry to execute
      vi.advanceTimersByTime(timeout)
    }

    const { promise } = doInitPings(
      [
        {
          protocol: "http:",
          hostname: "not.a.real.host",
          port: "3000",
          pathname: "/",
        } as URL,
      ],
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise

    // With Math.random() pinned to 0.5 the jitter multiplier is
    // 0.7 + 0.5 * 0.3 = 0.85. The capped windows are 10, 20, 40, 80, and 100 ms
    // (the last capped down from 160 ms). The first attempt is not jittered; the
    // rest are floored after the 0.85 multiplier -> [10, 17, 34, 68, 85].
    expect(timeouts).toEqual([10, 17, 34, 68, 85])
  })

  it("backs off independently for each target url", async () => {
    globalThis.fetch = vi
      .fn()
      // First Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Third Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Fourth Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Fifth Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Final Attempt (to avoid infinite loop)
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const timeouts: number[] = []
    const retryCallback = (
      _times: number,
      _errorDetails: ErrorDetails,
      timeout: number
    ): void => {
      timeouts.push(timeout)
      // Advance timers to allow the next retry to execute
      vi.advanceTimersByTime(timeout)
    }

    const { promise } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise

    expect(timeouts.length).toEqual(5)
    expect(timeouts[0]).toEqual(10)
    expect(timeouts[1]).toEqual(10)
    expect(timeouts[2]).toBeGreaterThan(timeouts[0])
    expect(timeouts[3]).toBeGreaterThan(timeouts[1])
  })

  it("resets timeout each ping call", async () => {
    globalThis.fetch = vi
      .fn()
      // First Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Second Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Third Connection attempt (successful)
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Fourth Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Fifth Connection attempt
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      // Final Attempt (to avoid infinite loop)
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const timeouts: number[] = []
    const retryCallback = (
      _times: number,
      _errorDetails: ErrorDetails,
      timeout: number
    ): void => {
      timeouts.push(timeout)
      // Advance timers to allow the next retry to execute
      vi.advanceTimersByTime(timeout)
    }

    const { promise: promise1 } = doInitPings(
      [
        {
          protocol: "http:",
          hostname: "not.a.real.host",
          port: "3000",
          pathname: "/",
        } as URL,
      ],
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise1

    const timeouts2: number[] = []
    const retryCallback2 = (
      _times: number,
      _errorDetails: ErrorDetails,
      timeout: number
    ): void => {
      timeouts2.push(timeout)
      // Advance timers to allow the next retry to execute
      vi.advanceTimersByTime(timeout)
    }

    const { promise: promise2 } = doInitPings(
      [
        {
          protocol: "http:",
          hostname: "not.a.real.host",
          port: "3000",
          pathname: "/",
        } as URL,
      ],
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback2,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Run any remaining timers to complete the ping process
    await vi.runAllTimersAsync()
    await promise2

    expect(timeouts[0]).toEqual(10)
    expect(timeouts[1]).toBeGreaterThan(timeouts[0])
    expect(timeouts2[0]).toEqual(10)
  })

  describe("calls sendClientError when we've reached connection error threshold", () => {
    it.each([
      {
        name: "with status = 403 response",
        errorType: "response" as const,
        responseOptions: { status: 403, statusText: "Forbidden" },
        expectedError: 403,
        expectedMessage: "Forbidden",
      },
      {
        name: "with status = 500 response",
        errorType: "response" as const,
        responseOptions: {
          status: 500,
          statusText: "Internal Server Error",
        },
        expectedError: 500,
        expectedMessage: "Internal Server Error",
      },
      {
        name: "with network error",
        errorType: "network" as const,
        expectedError: "No response received from server",
        expectedMessage: "Network error",
      },
      {
        name: "with timeout",
        errorType: "timeout" as const,
        expectedError: "DoInitPings timed out",
        expectedMessage: "Connection timed out - ECONNABORTED",
      },
      {
        name: "with HTTP status 0",
        errorType: "response" as const,
        responseOptions: { status: 0, statusText: "No Response" },
        expectedError: "Response received with status 0",
        expectedMessage: "No Response",
      },
      {
        name: "with a generic request setup error",
        errorType: "error" as const,
        error: new Error("request setup failed"),
        expectedError: "Error setting up request to server",
        expectedMessage: "request setup failed",
      },
    ])(
      "$name",
      async ({
        errorType,
        responseOptions,
        error,
        expectedError,
        expectedMessage,
      }) => {
        const sendClientErrorSpy = vi.fn()

        globalThis.fetch = setupFetchMockWithFailures(
          MAX_RETRIES_BEFORE_CLIENT_ERROR,
          errorType,
          responseOptions,
          error
        )

        const retryCallback = createTimerAdvancingRetryCallback()

        const { promise } = doInitPings(
          MOCK_PING_DATA.uri,
          MOCK_PING_DATA.timeoutMs,
          MOCK_PING_DATA.maxTimeoutMs,
          retryCallback,
          sendClientErrorSpy,
          MOCK_PING_DATA.setAllowedOrigins
        )

        await vi.runAllTimersAsync()
        await promise

        expect(sendClientErrorSpy).toHaveBeenCalledWith(
          expectedError,
          expectedMessage,
          expect.any(String)
        )
      }
    )
  })

  it("stops the loop on cancel and does not resurrect when an in-flight request settles", async () => {
    // Simulate a hanging request that we can settle manually AFTER cancel(),
    // reproducing the scenario where cancellation lands mid-request.
    let rejectInFlight: ((reason?: unknown) => void) | undefined
    const fetchMock = vi.fn().mockImplementation(
      () =>
        new Promise((_resolve, reject) => {
          rejectInFlight = reject
        })
    )
    globalThis.fetch = fetchMock

    const { promise, cancel } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      MOCK_PING_DATA.retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Let connect() fire the first health + host-config requests.
    await vi.advanceTimersByTimeAsync(0)
    const callsWhileInFlight = fetchMock.mock.calls.length
    expect(callsWhileInFlight).toBeGreaterThan(0)

    // Cancel while the requests are still in-flight.
    cancel()
    await expect(promise).rejects.toBeInstanceOf(PingCancelledError)

    // Settle the in-flight request as a failure. Previously this would re-arm
    // the retry loop, resurrecting a cancelled (and now untracked) ping loop.
    rejectInFlight?.(new TypeError("Network error"))
    await vi.advanceTimersByTimeAsync(MOCK_PING_DATA.maxTimeoutMs + 100)

    // No new requests fired, no retry scheduled, and no config applied after
    // cancellation.
    expect(fetchMock.mock.calls.length).toBe(callsWhileInFlight)
    expect(MOCK_PING_DATA.retryCallback).not.toHaveBeenCalled()
    expect(MOCK_PING_DATA.setAllowedOrigins).not.toHaveBeenCalled()
  })

  it("does not apply config or resolve when an in-flight request settles successfully after cancel", async () => {
    // Companion to the failure-path test above: exercises the success guard in
    // the Promise.all .then, ensuring a cancelled loop can't apply host config
    // or resolve when the in-flight requests settle successfully post-cancel.
    const resolveInFlight: Array<(value: unknown) => void> = []
    const fetchMock = vi.fn().mockImplementation(
      () =>
        new Promise(resolve => {
          resolveInFlight.push(resolve)
        })
    )
    globalThis.fetch = fetchMock

    const { promise, cancel } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      MOCK_PING_DATA.retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )

    // Let connect() fire the health + host-config requests in parallel.
    await vi.advanceTimersByTimeAsync(0)
    expect(resolveInFlight.length).toBe(2)

    // Cancel while both requests are still in-flight.
    cancel()
    await expect(promise).rejects.toBeInstanceOf(PingCancelledError)

    // Settle BOTH requests successfully. The .then guard must prevent
    // onHostConfigResp from firing and the promise from resolving.
    resolveInFlight.forEach(resolve => resolve(createSuccessResponse({})))
    await vi.advanceTimersByTimeAsync(MOCK_PING_DATA.maxTimeoutMs + 100)

    expect(MOCK_PING_DATA.setAllowedOrigins).not.toHaveBeenCalled()
    expect(MOCK_PING_DATA.retryCallback).not.toHaveBeenCalled()
  })

  it("does not schedule another ping after cancel is called from the retry callback", async () => {
    // Extra success responses would be consumed if cancel failed to stop the loop.
    globalThis.fetch = vi
      .fn()
      .mockRejectedValueOnce(createNetworkError())
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))
      .mockResolvedValueOnce(createSuccessResponse({}))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    let cancelPing: (() => void) | undefined = undefined
    const retryCallback: OnRetry = vi.fn(() => {
      cancelPing?.()
    })

    const { promise, cancel } = doInitPings(
      MOCK_PING_DATA.uri,
      MOCK_PING_DATA.timeoutMs,
      MOCK_PING_DATA.maxTimeoutMs,
      retryCallback,
      MOCK_PING_DATA.sendClientError,
      MOCK_PING_DATA.setAllowedOrigins
    )
    cancelPing = cancel

    await expect(promise).rejects.toBeInstanceOf(PingCancelledError)

    await vi.advanceTimersByTimeAsync(MOCK_PING_DATA.maxTimeoutMs + 100)

    expect(vi.mocked(globalThis.fetch).mock.calls.length).toBe(2)
    expect(MOCK_PING_DATA.setAllowedOrigins).not.toHaveBeenCalled()
  })
})

describe("WebsocketConnection", () => {
  let client: WebsocketConnection
  let server: WS
  let originalFetch: typeof globalThis.fetch

  beforeEach(() => {
    vi.useFakeTimers()
    server = new WS("ws://localhost:1234/_stcore/stream")

    originalFetch = globalThis.fetch
    globalThis.fetch = createFetchMock()

    client = new WebsocketConnection(createMockArgs())
  })

  afterEach(async () => {
    globalThis.fetch = originalFetch

    // @ts-expect-error - websocket is private
    if (client.websocket) {
      // @ts-expect-error - websocket is private
      client.websocket.close()
    }
    client.disconnect()
    server.close()
    // Drain and clear any pending timers scheduled by connection code
    // We intentionally await all timers to avoid post-teardown callbacks
    await vi.runAllTimersAsync()
    vi.clearAllTimers()
    vi.useRealTimers()
  })

  it("disconnect closes connection and sets state to DISCONNECTED_FOREVER", () => {
    client.disconnect()

    // @ts-expect-error - state is private
    expect(client.state).toBe(ConnectionState.DISCONNECTED_FOREVER)
    // @ts-expect-error - websocket is private
    expect(client.websocket).toBe(undefined)
  })

  it("reconnect closes connection and transitions to PINGING_SERVER when connected", () => {
    // @ts-expect-error - accessing private property for testing
    client.state = ConnectionState.CONNECTED
    client.reconnect()
    // @ts-expect-error - state is private
    expect(client.state).toBe(ConnectionState.PINGING_SERVER)
  })

  it("delays health pings when reconnecting after a websocket disconnect", async () => {
    const randomSpy = vi.spyOn(Math, "random").mockReturnValue(0.5)

    await vi.runAllTimersAsync()
    await server.connected
    vi.mocked(globalThis.fetch).mockClear()

    client.reconnect()

    // @ts-expect-error - accessing private property for testing
    expect(client.state).toBe(ConnectionState.PINGING_SERVER)
    expect(globalThis.fetch).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(expectedFirstReconnectDelayMs - 1)
    expect(globalThis.fetch).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(1)
    expect(globalThis.fetch).toHaveBeenCalledTimes(2)

    randomSpy.mockRestore()
  })

  it("grows the reconnect backoff window on consecutive disconnects", async () => {
    const randomSpy = vi.spyOn(Math, "random").mockReturnValue(0.5)

    await vi.runAllTimersAsync()
    await server.connected
    vi.mocked(globalThis.fetch).mockClear()

    // First disconnect: window is 250-500ms, so 0.5 jitter -> 375ms.
    client.reconnect()
    await vi.advanceTimersByTimeAsync(expectedFirstReconnectDelayMs - 1)
    expect(globalThis.fetch).not.toHaveBeenCalled()

    // Force a second consecutive disconnect without a successful connect in
    // between (assigning the state directly avoids resetting the attempt
    // counter). This also cancels the still-pending first-attempt ping.
    // @ts-expect-error - accessing private property for testing
    client.state = ConnectionState.CONNECTED
    client.reconnect()

    // The window now doubles to 500-1000ms, so 0.5 jitter -> 750ms. The
    // previously scheduled ping was cancelled, so nothing fires before then.
    await vi.advanceTimersByTimeAsync(RECONNECT_BASE_RETRY_PERIOD_MS * 1.5 - 1)
    expect(globalThis.fetch).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(1)
    expect(globalThis.fetch).toHaveBeenCalledTimes(2)

    randomSpy.mockRestore()
  })

  it("cancels the pending reconnect ping when disconnected during the delay", async () => {
    const randomSpy = vi.spyOn(Math, "random").mockReturnValue(0.5)

    await vi.runAllTimersAsync()
    await server.connected
    vi.mocked(globalThis.fetch).mockClear()

    client.reconnect()
    // @ts-expect-error - accessing private property for testing
    expect(client.state).toBe(ConnectionState.PINGING_SERVER)

    client.disconnect()

    // @ts-expect-error - accessing private property for testing
    expect(client.state).toBe(ConnectionState.DISCONNECTED_FOREVER)

    // The scheduled ping should never fire after a permanent disconnect.
    await vi.runAllTimersAsync()
    expect(globalThis.fetch).not.toHaveBeenCalled()

    randomSpy.mockRestore()
  })

  it("resets the reconnect backoff window after a successful reconnect", async () => {
    const randomSpy = vi.spyOn(Math, "random").mockReturnValue(0.5)

    await vi.runAllTimersAsync()
    await server.connected

    // First disconnect bumps the attempt counter and schedules a delayed ping.
    client.reconnect()
    // @ts-expect-error - accessing private property for testing
    expect(client.reconnectAttempt).toBe(1)

    // Completing the reconnect cycle returns the client to CONNECTED, which
    // resets the attempt counter back to zero.
    await vi.runAllTimersAsync()
    await server.connected
    // @ts-expect-error - accessing private property for testing
    expect(client.state).toBe(ConnectionState.CONNECTED)
    // @ts-expect-error - accessing private property for testing
    expect(client.reconnectAttempt).toBe(0)

    vi.mocked(globalThis.fetch).mockClear()

    // The next disconnect must start from the base window again (375ms with
    // 0.5 jitter), proving the window was not left inflated.
    client.reconnect()
    await vi.advanceTimersByTimeAsync(expectedFirstReconnectDelayMs - 1)
    expect(globalThis.fetch).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(1)
    expect(globalThis.fetch).toHaveBeenCalledTimes(2)

    randomSpy.mockRestore()
  })

  it("caps the reconnect backoff window at the configured maximum", () => {
    const randomSpy = vi.spyOn(Math, "random").mockReturnValue(0.5)

    // Simulate a long streak of consecutive failed reconnects so the
    // exponential window would far exceed the cap if left unbounded.
    // @ts-expect-error - accessing private property for testing
    client.reconnectAttempt = 20

    // @ts-expect-error - accessing private method for testing
    const delayMs = client.nextReconnectDelayMs()

    // With a maxed-out window the equal-jitter delay is window/2 + 0.5*window/2
    // = 0.75 * window, and the window itself is clamped to the maximum.
    expect(delayMs).toBe(RECONNECT_MAXIMUM_RETRY_PERIOD_MS * 0.75)
    // @ts-expect-error - accessing private method for testing
    expect(client.nextReconnectDelayMs()).toBeLessThanOrEqual(
      RECONNECT_MAXIMUM_RETRY_PERIOD_MS
    )

    randomSpy.mockRestore()
  })

  it("probes the health endpoint immediately on the initial connection", async () => {
    // The beforeEach constructs `client`, which transitions INITIAL ->
    // PINGING_SERVER on INITIALIZED. This initial path must not apply any
    // reconnect backoff: the attempt counter stays at zero, no reconnect delay
    // timer is scheduled, and the health probe is dispatched immediately.
    // @ts-expect-error - accessing private property for testing
    expect(client.state).toBe(ConnectionState.PINGING_SERVER)
    // @ts-expect-error - accessing private property for testing
    expect(client.reconnectAttempt).toBe(0)
    // @ts-expect-error - accessing private property for testing
    expect(client.reconnectDelayTimeout).toBeUndefined()

    await vi.advanceTimersByTimeAsync(0)
    expect(globalThis.fetch).toHaveBeenCalled()
  })

  it("reconnect does nothing if not connected", () => {
    // @ts-expect-error - accessing private property for testing
    client.state = ConnectionState.PINGING_SERVER
    client.reconnect()
    // @ts-expect-error - state is private
    expect(client.state).toBe(ConnectionState.PINGING_SERVER)
  })

  it("pins to the connected URI so reconnects skip path discovery", () => {
    const baseUriPartsList = [
      {
        protocol: "http:",
        hostname: "a.example.com",
        port: "1234",
        pathname: "/",
      } as URL,
      {
        protocol: "http:",
        hostname: "b.example.com",
        port: "1234",
        pathname: "/",
      } as URL,
    ]
    const ws = new WebsocketConnection(createMockArgs({ baseUriPartsList }))

    // Before connecting, all candidate URIs are probed (path discovery).
    // @ts-expect-error - accessing private method for testing
    expect(ws.getBaseUrisToProbe()).toEqual(baseUriPartsList)

    // Simulate a successful WebSocket connection on the second URI.
    // @ts-expect-error - accessing private property for testing
    ws.uriIndex = 1
    // @ts-expect-error - accessing private property for testing
    ws.state = ConnectionState.CONNECTING
    // @ts-expect-error - accessing private method for testing
    ws.stepFsm("CONNECTION_SUCCEEDED")

    // Entering CONNECTED records the working URI...
    // @ts-expect-error - accessing private property for testing
    expect(ws.connectedUriIndex).toBe(1)
    // ...so reconnects probe only that URI.
    // @ts-expect-error - accessing private method for testing
    expect(ws.getBaseUrisToProbe()).toEqual([baseUriPartsList[1]])

    ws.disconnect()
  })

  it("pins the connected index to the socket's URI even if uriIndex changed (bypass)", () => {
    const baseUriPartsList = [
      {
        protocol: "http:",
        hostname: "a.example.com",
        port: "1234",
        pathname: "/",
      } as URL,
      {
        protocol: "http:",
        hostname: "b.example.com",
        port: "1234",
        pathname: "/",
      } as URL,
    ]
    // Pending fetch so the initial ping can't resolve and interfere.
    globalThis.fetch = vi.fn().mockImplementation(() => new Promise(() => {}))
    const ws = new WebsocketConnection(createMockArgs({ baseUriPartsList }))

    // Simulate bypass mode: the socket was created from index 0, but a
    // background ping has since overwritten uriIndex to a different candidate.
    // @ts-expect-error - accessing private property for testing
    ws.socketUriIndex = 0
    // @ts-expect-error - accessing private property for testing
    ws.uriIndex = 1
    // @ts-expect-error - accessing private property for testing
    ws.state = ConnectionState.CONNECTING
    // @ts-expect-error - accessing private method for testing
    ws.stepFsm("CONNECTION_SUCCEEDED")

    // The pin must follow the URI the socket actually used (0), not the
    // clobbered uriIndex, and uriIndex is realigned to match.
    // @ts-expect-error - accessing private property for testing
    expect(ws.connectedUriIndex).toBe(0)
    // @ts-expect-error - accessing private property for testing
    expect(ws.uriIndex).toBe(0)

    ws.disconnect()
  })

  it("remaps the resolved ping index back to the pinned URI on reconnect", async () => {
    const baseUriPartsList = [
      {
        protocol: "http:",
        hostname: "other.example.com",
        port: "9999",
        pathname: "/",
      } as URL,
      {
        protocol: "http:",
        hostname: "localhost",
        port: "1234",
        pathname: "/",
      } as URL,
    ]
    // Pending fetch so the constructor's ping can't resolve; cancel it so it
    // can't retry-loop during teardown.
    globalThis.fetch = vi.fn().mockImplementation(() => new Promise(() => {}))
    const ws = new WebsocketConnection(createMockArgs({ baseUriPartsList }))
    // @ts-expect-error - cancelling the constructor's auto-started ping loop
    ws.pingRequest?.cancel()

    // Simulate a prior successful connection pinned to index 1.
    // @ts-expect-error - accessing private property for testing
    ws.connectedUriIndex = 1
    // @ts-expect-error - accessing private property for testing
    ws.uriIndex = 1

    // A reconnect ping probes only the pinned single-URI list, so doInitPings
    // resolves index 0, which must be remapped back to the real index (1).
    globalThis.fetch = createFetchMock()
    // @ts-expect-error - accessing private property for testing
    ws.state = ConnectionState.PINGING_SERVER
    // @ts-expect-error - accessing private method for testing
    const pingPromise = ws.pingServer()
    // Advance well past any scheduled initial reconnect delay before the first
    // ping fires (reconnect pings may be delayed up to a few seconds).
    await vi.advanceTimersByTimeAsync(4000)
    await pingPromise

    // @ts-expect-error - accessing private property for testing
    expect(ws.uriIndex).toBe(1)

    ws.disconnect()
  })

  it("does not overwrite the pinned URI index when a background ping resolves", async () => {
    const baseUriPartsList = [
      {
        protocol: "http:",
        hostname: "localhost",
        port: "1234",
        pathname: "/",
      } as URL,
      {
        protocol: "http:",
        hostname: "other.example.com",
        port: "9999",
        pathname: "/",
      } as URL,
    ]
    // Pending fetch so the constructor's ping can't resolve; cancel it so it
    // can't retry-loop during teardown.
    globalThis.fetch = vi.fn().mockImplementation(() => new Promise(() => {}))
    const ws = new WebsocketConnection(createMockArgs({ baseUriPartsList }))
    // @ts-expect-error - cancelling the constructor's auto-started ping loop
    ws.pingRequest?.cancel()

    // Simulate an already-connected, pinned-to-index-1 state.
    // @ts-expect-error - accessing private property for testing
    ws.connectedUriIndex = 1
    // @ts-expect-error - accessing private property for testing
    ws.uriIndex = 1

    // The background ping resolves (index 0) but the guard must keep the pinned
    // index rather than clobbering it.
    globalThis.fetch = createFetchMock()
    // @ts-expect-error - accessing private method for testing
    const bgPromise = ws.pingServerInBackground()
    await vi.advanceTimersByTimeAsync(4000)
    await bgPromise

    // @ts-expect-error - accessing private property for testing
    expect(ws.uriIndex).toBe(1)

    ws.disconnect()
  })

  it("increments message cache run count", () => {
    const incrementRunCountSpy = vi.spyOn(
      // @ts-expect-error - cache is private
      client.cache,
      "incrementRunCount"
    )

    const TEST_MAX_MESSAGE_AGE = 10
    client.incrementMessageCacheRunCount(TEST_MAX_MESSAGE_AGE, ["testId"], 7)

    expect(incrementRunCountSpy).toHaveBeenCalledWith(
      TEST_MAX_MESSAGE_AGE,
      ["testId"],
      7
    )
  })

  it("gets cached message hashes from cache", () => {
    const advertiseMessageHashesSpy = vi
      .spyOn(
        // @ts-expect-error - cache is private
        client.cache,
        "advertiseMessageHashes"
      )
      .mockReturnValue(["hash1", "hash2"])

    const result = client.advertiseMessageHashes(7)

    expect(advertiseMessageHashesSpy).toHaveBeenCalledExactlyOnceWith(7)
    expect(result).toEqual(["hash1", "hash2"])
  })

  it("sends message with correct arguments", async () => {
    // Advance fake timers to allow connection process to complete
    await vi.runAllTimersAsync()
    await server.connected

    // @ts-expect-error - websocket is private
    const sendSpy = vi.spyOn(client.websocket, "send")

    const TEST_BACK_MSG = {}
    client.sendMessage(TEST_BACK_MSG)

    const msg = BackMsg.create(TEST_BACK_MSG)
    const buffer = BackMsg.encode(msg).finish()
    const encodedMessage = new Uint8Array(
      buffer.buffer,
      buffer.byteOffset,
      buffer.byteLength
    )

    expect(sendSpy).toHaveBeenCalledWith(encodedMessage)
  })

  it("sends context fields set to false or 0, which the server reads as stated", async () => {
    await vi.runAllTimersAsync()
    await server.connected

    // @ts-expect-error - websocket is private
    const sendSpy = vi.spyOn(client.websocket, "send")

    client.sendMessage({
      rerunScript: { contextInfo: { isEmbedded: false, timezoneOffset: 0 } },
    })

    const [sentBytes] = sendSpy.mock.calls[0] as unknown as [Uint8Array]
    const contextInfo = BackMsg.decode(sentBytes).rerunScript?.contextInfo
    expect(contextInfo?.isEmbedded).toBe(false)
    expect(contextInfo?.timezoneOffset).toBe(0)
    expect(contextInfo?.locale).toBeNull()
  })

  it("dispatches queued messages in arrival order if a later payload resolves first", async () => {
    // @ts-expect-error - private args for test
    const onMessage = client.args.onMessage as ReturnType<typeof vi.fn>
    onMessage.mockClear()

    const firstPayload = Promise.withResolvers<ForwardMsg>()
    const secondPayload = Promise.withResolvers<ForwardMsg>()
    const payloads = [firstPayload, secondPayload]
    let callIndex = 0

    // @ts-expect-error - private cache for test
    vi.spyOn(client.cache, "processMessagePayload").mockImplementation(
      async () => {
        const deferred = payloads[callIndex]
        callIndex += 1
        return deferred.promise
      }
    )

    const firstMsg = ForwardMsg.fromObject({ hash: "msg-0" })
    const secondMsg = ForwardMsg.fromObject({ hash: "msg-1-is-longer" })
    const encode = (msg: ForwardMsg): ArrayBuffer => {
      const bytes = ForwardMsg.encode(msg).finish()
      const copy = new Uint8Array(bytes.byteLength)
      copy.set(bytes)
      return copy.buffer
    }
    const firstFrame = encode(firstMsg)
    const secondFrame = encode(secondMsg)

    // @ts-expect-error - private handleMessage for test
    const firstHandle = client.handleMessage(firstFrame)
    // @ts-expect-error - private handleMessage for test
    const secondHandle = client.handleMessage(secondFrame)

    secondPayload.resolve(secondMsg)
    await secondHandle
    expect(onMessage).not.toHaveBeenCalled()
    // @ts-expect-error - private messageQueue for test
    expect(client.messageQueue.size).toBe(1)

    firstPayload.resolve(firstMsg)
    await firstHandle

    expect(onMessage.mock.calls.map(call => call[0].hash)).toEqual([
      "msg-0",
      "msg-1-is-longer",
    ])
    // Each message keeps its own size while it waits in the queue.
    expect(onMessage.mock.calls.map(call => call[1])).toEqual([
      { byteLength: firstFrame.byteLength },
      { byteLength: secondFrame.byteLength },
    ])
    // @ts-expect-error - private messageQueue for test
    expect(client.messageQueue.size).toBe(0)
  })

  describe("getBaseUriParts", () => {
    it("returns correct base uri parts when ConnectionState == Connected", () => {
      // @ts-expect-error - state is private
      client.state = ConnectionState.CONNECTED

      expect(client.getBaseUriParts()).toEqual(
        createMockArgs().baseUriPartsList[0]
      )
    })

    it("returns undefined when ConnectionState != Connected", () => {
      expect(client.getBaseUriParts()).toBeUndefined()
    })
  })
})

describe("WebsocketConnection auth token handling", () => {
  let originalFetch: typeof globalThis.fetch

  let websocketSpy: (url: string, protocols?: string | string[]) => void
  let originalWebSocket: typeof WebSocket
  let pingServerSpy: MockInstance

  class MockWebSocket {
    public url: string
    public protocols?: string | string[]
    public binaryType = "blob"
    public readyState = 0

    constructor(url: string, protocols?: string | string[]) {
      this.url = url
      this.protocols = protocols
    }

    public addEventListener(
      _type: string,
      _listener: (event: Event) => void
    ): void {
      // No-op: auth tests only care that listeners can be registered
    }

    public close(): void {
      this.readyState = 3
    }

    public send(_data: unknown): void {
      // No-op: auth tests don't assert on sent data
    }
  }

  beforeEach(() => {
    websocketSpy = vi.fn()
    originalWebSocket = globalThis.WebSocket

    // Provide a minimal WebSocket implementation for auth tests that
    // records constructor arguments and supports the methods our code uses.
    const MockWebSocketWithSpy = class extends MockWebSocket {
      constructor(url: string, protocols?: string | string[]) {
        websocketSpy(url, protocols)
        super(url, protocols)
      }
    }

    globalThis.WebSocket = MockWebSocketWithSpy as unknown as typeof WebSocket

    originalFetch = globalThis.fetch
    globalThis.fetch = createFetchMock()

    // Prevent the internal ping loop from scheduling timers or websockets
    // for these auth-only tests.
    pingServerSpy = vi
      .spyOn(
        WebsocketConnection.prototype as unknown as Record<
          string,
          () => Promise<void>
        >,
        "pingServer"
      )
      .mockResolvedValue(undefined)
  })

  afterEach(() => {
    vi.restoreAllMocks()
    globalThis.fetch = originalFetch
    globalThis.WebSocket = originalWebSocket
    pingServerSpy.mockRestore()
  })

  it("always sets first Sec-WebSocket-Protocol option to 'streamlit'", async () => {
    const resetHostAuthToken = vi.fn()
    const ws = new WebsocketConnection(createMockArgs({ resetHostAuthToken }))

    // Set correct state for this action
    // @ts-expect-error - state is private
    ws.state = ConnectionState.CONNECTING
    // @ts-expect-error - connectToWebSocket is private
    await ws.connectToWebSocket()

    expect(websocketSpy).toHaveBeenCalledWith(
      "ws://localhost:1234/_stcore/stream",
      ["streamlit", "PLACEHOLDER_AUTH_TOKEN"]
    )
    expect(resetHostAuthToken).toHaveBeenCalledTimes(1)
  })

  it("sets second Sec-WebSocket-Protocol option to value from claimHostAuthToken", async () => {
    const resetHostAuthToken = vi.fn()
    const ws = new WebsocketConnection(
      createMockArgs({
        claimHostAuthToken: () => Promise.resolve("iAmAnAuthToken"),
        resetHostAuthToken,
      })
    )

    // Set correct state for this action
    // @ts-expect-error - state is private
    ws.state = ConnectionState.CONNECTING
    // @ts-expect-error - connectToWebSocket is private
    await ws.connectToWebSocket()

    expect(websocketSpy).toHaveBeenCalledWith(
      "ws://localhost:1234/_stcore/stream",
      ["streamlit", "iAmAnAuthToken"]
    )
  })

  it("sets third Sec-WebSocket-Protocol option to lastSessionId if available", async () => {
    const ws = new WebsocketConnection(
      createMockArgs({ getLastSessionId: () => "lastSessionId" })
    )

    // Set correct state for this action
    // @ts-expect-error - state is private
    ws.state = ConnectionState.CONNECTING
    // @ts-expect-error - connectToWebSocket is private
    await ws.connectToWebSocket()

    // "lastSessionId" should be the WebSocket's session token
    expect(websocketSpy).toHaveBeenCalledWith(
      "ws://localhost:1234/_stcore/stream",
      ["streamlit", "PLACEHOLDER_AUTH_TOKEN", "lastSessionId"]
    )
  })

  it("sets both host provided auth token and lastSessionId if both set", async () => {
    const resetHostAuthToken = vi.fn()
    const ws = new WebsocketConnection(
      createMockArgs({
        getLastSessionId: () => "lastSessionId",
        claimHostAuthToken: () => Promise.resolve("iAmAnAuthToken"),
        resetHostAuthToken,
      })
    )

    // Set correct state for this action
    // @ts-expect-error - state is private
    ws.state = ConnectionState.CONNECTING

    // @ts-expect-error - connectToWebSocket is private
    await ws.connectToWebSocket()

    expect(websocketSpy).toHaveBeenCalledWith(
      "ws://localhost:1234/_stcore/stream",
      ["streamlit", "iAmAnAuthToken", "lastSessionId"]
    )
    expect(resetHostAuthToken).toHaveBeenCalledTimes(1)
  })

  const mockDocumentCookieReadFailure = (): void => {
    vi.spyOn(document, "cookie", "get").mockImplementation(() => {
      throw new DOMException(
        "The document is sandboxed and lacks the 'allow-same-origin' flag.",
        "SecurityError"
      )
    })
  }

  it("uses the placeholder auth token when document.cookie throws", async () => {
    mockDocumentCookieReadFailure()

    const resetHostAuthToken = vi.fn()
    const ws = new WebsocketConnection(createMockArgs({ resetHostAuthToken }))

    // Set correct state for this action
    // @ts-expect-error - state is private
    ws.state = ConnectionState.CONNECTING
    // @ts-expect-error - connectToWebSocket is private
    await ws.connectToWebSocket()

    expect(websocketSpy).toHaveBeenCalledWith(
      "ws://localhost:1234/_stcore/stream",
      ["streamlit", "PLACEHOLDER_AUTH_TOKEN"]
    )
    expect(resetHostAuthToken).toHaveBeenCalledTimes(1)
  })

  it("prefers the host auth token when document.cookie throws", async () => {
    mockDocumentCookieReadFailure()

    const resetHostAuthToken = vi.fn()
    const ws = new WebsocketConnection(
      createMockArgs({
        claimHostAuthToken: () => Promise.resolve("iAmAnAuthToken"),
        resetHostAuthToken,
      })
    )

    // Set correct state for this action
    // @ts-expect-error - state is private
    ws.state = ConnectionState.CONNECTING
    // @ts-expect-error - connectToWebSocket is private
    await ws.connectToWebSocket()

    expect(websocketSpy).toHaveBeenCalledWith(
      "ws://localhost:1234/_stcore/stream",
      ["streamlit", "iAmAnAuthToken"]
    )
    expect(resetHostAuthToken).toHaveBeenCalledTimes(1)
  })
})

describe("WebsocketConnection FSM fast-path behavior", () => {
  let originalFetch: typeof globalThis.fetch

  beforeEach(() => {
    vi.useFakeTimers()
    originalFetch = globalThis.fetch
  })

  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
    globalThis.fetch = originalFetch
    globalThis.__mockStreamlitConfig = {}
  })

  it("uses default path (PINGING_SERVER) when enableBypass is false", () => {
    globalThis.fetch = createFetchMock()

    const args = createMockArgs({ enableBypass: false })
    const ws = new WebsocketConnection(args)

    // Should transition to PINGING_SERVER, not CONNECTING
    expect(
      args.onConnectionStateChange as ReturnType<typeof vi.fn>
    ).toHaveBeenCalledWith(ConnectionState.PINGING_SERVER, undefined)

    ws.disconnect()
  })

  it("runs background pings and calls onHostConfigResp in fast-path mode", async () => {
    globalThis.fetch = vi
      .fn()
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HEALTH_RESPONSE))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const args = createMockArgs({ enableBypass: true })
    const ws = new WebsocketConnection(args)

    // Bypass: should be in CONNECTING immediately
    expect(
      args.onConnectionStateChange as ReturnType<typeof vi.fn>
    ).toHaveBeenCalledWith(ConnectionState.CONNECTING, undefined)

    // Flush the microtask queue to allow the fetch promises to resolve
    await vi.advanceTimersByTimeAsync(0)

    // onHostConfigResp should have been called by background pings
    expect(args.onHostConfigResp).toHaveBeenCalledWith(
      expect.objectContaining({
        allowedOrigins: expect.any(Array),
      })
    )

    ws.disconnect()
  })

  it("does not transition to PINGING_SERVER in fast-path mode", () => {
    globalThis.fetch = createFetchMock()

    const args = createMockArgs({ enableBypass: true })
    const ws = new WebsocketConnection(args)

    const stateChangeCalls = (
      args.onConnectionStateChange as ReturnType<typeof vi.fn>
    ).mock.calls

    // Should NOT have called with PINGING_SERVER
    const hasPingingState = stateChangeCalls.some(
      call => call[0] === ConnectionState.PINGING_SERVER
    )
    expect(hasPingingState).toBe(false)

    ws.disconnect()
  })

  it("keeps retrying background pings on failure without disconnecting", async () => {
    // Simulate persistent network failure for pings
    globalThis.fetch = vi
      .fn()
      .mockRejectedValue(new TypeError("Network error"))

    const args = createMockArgs({ enableBypass: true })
    const ws = new WebsocketConnection(args)

    // Should start in CONNECTING
    expect(
      args.onConnectionStateChange as ReturnType<typeof vi.fn>
    ).toHaveBeenCalledWith(ConnectionState.CONNECTING, undefined)

    // Allow background pings to fail and retry multiple times
    await vi.advanceTimersByTimeAsync(0)

    // Allow time for several retries
    for (let i = 0; i < MAX_RETRIES_BEFORE_CLIENT_ERROR + 2; i++) {
      await vi.advanceTimersByTimeAsync(PING_MINIMUM_RETRY_PERIOD_MS + 100)
    }

    // onRetry should have been called multiple times (background pings keep retrying)
    expect(args.onRetry).toHaveBeenCalled()

    // Should still be in CONNECTING (not disconnected)
    // Background pings retry indefinitely, they don't cause FATAL_ERROR
    const stateChangeCalls = (
      args.onConnectionStateChange as ReturnType<typeof vi.fn>
    ).mock.calls
    const hasDisconnectedState = stateChangeCalls.some(
      call => call[0] === ConnectionState.DISCONNECTED_FOREVER
    )
    expect(hasDisconnectedState).toBe(false)

    ws.disconnect()
  })

  it("calls onRetry when background pings fail and retry", async () => {
    // First call fails, subsequent calls succeed
    globalThis.fetch = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("Network error"))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HEALTH_RESPONSE))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const args = createMockArgs({ enableBypass: true })
    const ws = new WebsocketConnection(args)

    // Allow initial failure and retry
    await vi.advanceTimersByTimeAsync(0)
    await vi.advanceTimersByTimeAsync(PING_MINIMUM_RETRY_PERIOD_MS + 100)

    // onRetry should have been called
    expect(args.onRetry).toHaveBeenCalled()

    ws.disconnect()
  })

  it("successfully retrieves full config when background pings succeed", async () => {
    // Both endpoints succeed
    globalThis.fetch = vi
      .fn()
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HEALTH_RESPONSE))
      .mockResolvedValueOnce(createSuccessResponse(MOCK_HOST_CONFIG_RESPONSE))

    const args = createMockArgs({ enableBypass: true })
    const ws = new WebsocketConnection(args)

    // Allow background pings to complete
    await vi.advanceTimersByTimeAsync(0)

    // onHostConfigResp should be called with config from endpoint
    expect(args.onHostConfigResp).toHaveBeenCalledWith(
      expect.objectContaining({
        allowedOrigins: expect.any(Array),
      })
    )

    // Should stay connected since pings succeeded
    const stateChangeCalls = (
      args.onConnectionStateChange as ReturnType<typeof vi.fn>
    ).mock.calls
    const hasDisconnectedState = stateChangeCalls.some(
      call => call[0] === ConnectionState.DISCONNECTED_FOREVER
    )
    expect(hasDisconnectedState).toBe(false)

    ws.disconnect()
  })

  it("handles background ping cancellation gracefully on disconnect", async () => {
    globalThis.fetch = vi.fn().mockImplementation(
      () =>
        new Promise(resolve => {
          setTimeout(
            () => resolve(createSuccessResponse(MOCK_HEALTH_RESPONSE)),
            1000
          )
        })
    )

    const args = createMockArgs({ enableBypass: true })
    const ws = new WebsocketConnection(args)

    // Start background pings
    await vi.advanceTimersByTimeAsync(0)

    // Disconnect before pings complete
    ws.disconnect()

    // Should transition to DISCONNECTED_FOREVER
    expect(
      args.onConnectionStateChange as ReturnType<typeof vi.fn>
    ).toHaveBeenCalledWith(ConnectionState.DISCONNECTED_FOREVER, undefined)
  })

  it("does not orphan ping request when bypass transitions to PINGING_SERVER", async () => {
    // This test verifies the race condition fix where:
    // 1. Bypass mode starts background pings (stores ping request)
    // 2. We manually transition to PINGING_SERVER (simulating WS failure)
    // 3. New pingServer() is called (starts new ping request)
    // 4. Background ping's finally block runs but should NOT clear new ping request
    // 5. disconnect() should successfully cancel the active request

    // Mock fetch to return pending promises (never resolve)
    // This simulates slow pings that get cancelled
    const backgroundPingPromise = new Promise(() => {
      /* never resolves */
    })
    const foregroundPingPromise = new Promise(() => {
      /* never resolves */
    })

    globalThis.fetch = vi
      .fn()
      // First two calls are for background ping (health + host-config)
      .mockReturnValueOnce(backgroundPingPromise)
      .mockReturnValueOnce(backgroundPingPromise)
      // Next two calls are for foreground ping after transition
      .mockReturnValueOnce(foregroundPingPromise)
      .mockReturnValueOnce(foregroundPingPromise)

    const args = createMockArgs({ enableBypass: true })
    const ws = new WebsocketConnection(args)

    // Should start in CONNECTING (bypass mode)
    expect(
      args.onConnectionStateChange as ReturnType<typeof vi.fn>
    ).toHaveBeenCalledWith(ConnectionState.CONNECTING, undefined)

    // Allow background pings to start
    await vi.advanceTimersByTimeAsync(0)

    // Manually trigger transition to PINGING_SERVER (simulating WS connection failure)
    // This will start a new ping request via pingServer()
    // @ts-expect-error - Accessing private method for testing
    ws.stepFsm("CONNECTION_ERROR", "Simulated connection failure")

    // Allow new ping to start
    await vi.advanceTimersByTimeAsync(0)

    // Should have transitioned to PINGING_SERVER
    const stateChangeCalls = (
      args.onConnectionStateChange as ReturnType<typeof vi.fn>
    ).mock.calls
    const hasPingingState = stateChangeCalls.some(
      call => call[0] === ConnectionState.PINGING_SERVER
    )
    expect(hasPingingState).toBe(true)

    // Now disconnect - this should successfully cancel the active ping request
    // If the race condition existed, the background ping's finally would have
    // cleared this.pingRequest, making it undefined and unable to cancel
    ws.disconnect()

    // Verify we transitioned to DISCONNECTED_FOREVER (no errors thrown)
    expect(
      args.onConnectionStateChange as ReturnType<typeof vi.fn>
    ).toHaveBeenCalledWith(ConnectionState.DISCONNECTED_FOREVER, undefined)

    // The test passing without errors verifies the fix works correctly
  })
})

describe("WebsocketConnection unexpected frames", () => {
  type SocketListener = (event: MessageEvent) => void

  class MockWebSocket {
    public url: string
    public protocols?: string | string[]
    public binaryType = "blob"
    public readyState = 0
    public readonly listeners = new Map<string, SocketListener[]>()

    constructor(url: string, protocols?: string | string[]) {
      this.url = url
      this.protocols = protocols
    }

    public addEventListener(type: string, listener: SocketListener): void {
      const existing = this.listeners.get(type) ?? []
      existing.push(listener)
      this.listeners.set(type, existing)
    }

    public dispatchMessage(data: unknown): void {
      for (const listener of this.listeners.get("message") ?? []) {
        listener({ data } as MessageEvent)
      }
    }

    public close(): void {
      this.readyState = 3
    }

    public send(_data: unknown): void {
      // No-op: these tests only dispatch inbound frames
    }
  }

  let originalWebSocket: typeof WebSocket
  let lastSocket: MockWebSocket | undefined
  let pingServerSpy: MockInstance

  function createMockWebSocket(
    url: string,
    protocols?: string | string[]
  ): MockWebSocket {
    const socket = new MockWebSocket(url, protocols)
    lastSocket = socket
    return socket
  }

  beforeEach(() => {
    originalWebSocket = globalThis.WebSocket
    lastSocket = undefined
    globalThis.WebSocket = createMockWebSocket as unknown as typeof WebSocket

    pingServerSpy = vi
      .spyOn(
        WebsocketConnection.prototype as unknown as Record<
          string,
          () => Promise<void>
        >,
        "pingServer"
      )
      .mockResolvedValue(undefined)
  })

  afterEach(() => {
    globalThis.WebSocket = originalWebSocket
    pingServerSpy.mockRestore()
  })

  async function connectClient(): Promise<{
    ws: WebsocketConnection
    socket: MockWebSocket
    args: Args
  }> {
    const args = createMockArgs()
    const ws = new WebsocketConnection(args)
    // @ts-expect-error - private state for test
    ws.state = ConnectionState.CONNECTING
    // @ts-expect-error - private connectToWebSocket for test
    await ws.connectToWebSocket()
    if (!lastSocket) {
      throw new Error("Expected MockWebSocket to be constructed")
    }
    return { ws, socket: lastSocket, args }
  }

  function spyHandleMessage(ws: WebsocketConnection): MockInstance {
    return vi.spyOn(
      ws as unknown as {
        handleMessage: (data: ArrayBuffer) => Promise<void>
      },
      "handleMessage"
    )
  }

  it("treats a non-ArrayBuffer frame as a fatal protocol mismatch", async () => {
    const { ws, socket, args } = await connectClient()
    const handleMessage = spyHandleMessage(ws)

    socket.dispatchMessage("proxy-keepalive")

    expect(handleMessage).not.toHaveBeenCalled()
    expect(args.sendClientError).toHaveBeenCalledWith(
      "Websocket connection fatal error encountered",
      expect.stringContaining("Unexpected Websocket message type"),
      "Websocket Connection"
    )
    expect(args.onConnectionStateChange).toHaveBeenCalledWith(
      ConnectionState.DISCONNECTED_FOREVER,
      expect.objectContaining({
        message: expect.stringContaining("Unexpected Websocket message type"),
      })
    )
    ws.disconnect()
  })

  it("forwards ArrayBuffer frames to handleMessage", async () => {
    const { ws, socket, args } = await connectClient()
    const handleMessage = spyHandleMessage(ws).mockResolvedValue(undefined)
    const payload = new ArrayBuffer(8)

    socket.dispatchMessage(payload)

    expect(handleMessage).toHaveBeenCalledWith(payload)
    expect(args.sendClientError).not.toHaveBeenCalled()
    expect(args.onConnectionStateChange).not.toHaveBeenCalledWith(
      ConnectionState.DISCONNECTED_FOREVER,
      expect.anything()
    )
    ws.disconnect()
  })
})

describe("WebsocketConnection close diagnostics", () => {
  type SocketListener = (event: Event) => void

  class MockWebSocket {
    public url: string
    public protocols?: string | string[]
    public binaryType = "blob"
    public readyState = 0
    public readonly listeners = new Map<string, SocketListener[]>()

    constructor(url: string, protocols?: string | string[]) {
      this.url = url
      this.protocols = protocols
    }

    public addEventListener(type: string, listener: SocketListener): void {
      const existing = this.listeners.get(type) ?? []
      existing.push(listener)
      this.listeners.set(type, existing)
    }

    public dispatchClose(event: {
      code: number
      reason: string
      wasClean: boolean
    }): void {
      for (const listener of this.listeners.get("close") ?? []) {
        listener(event as CloseEvent)
      }
    }

    public close(): void {
      this.readyState = 3
    }

    public send(_data: unknown): void {
      // No-op: these tests only dispatch inbound close events
    }
  }

  let originalWebSocket: typeof WebSocket
  let lastSocket: MockWebSocket | undefined
  let pingServerSpy: MockInstance
  const logger = getLogger("WebsocketConnection")

  function createMockWebSocket(
    url: string,
    protocols?: string | string[]
  ): MockWebSocket {
    const socket = new MockWebSocket(url, protocols)
    lastSocket = socket
    return socket
  }

  beforeEach(() => {
    originalWebSocket = globalThis.WebSocket
    lastSocket = undefined
    globalThis.WebSocket = createMockWebSocket as unknown as typeof WebSocket

    pingServerSpy = vi
      .spyOn(
        WebsocketConnection.prototype as unknown as Record<
          string,
          () => Promise<void>
        >,
        "pingServer"
      )
      .mockResolvedValue(undefined)
  })

  afterEach(() => {
    globalThis.WebSocket = originalWebSocket
    pingServerSpy.mockRestore()
    vi.restoreAllMocks()
  })

  async function connectClient(): Promise<{
    ws: WebsocketConnection
    socket: MockWebSocket
    args: Args
  }> {
    const args = createMockArgs()
    const ws = new WebsocketConnection(args)
    // @ts-expect-error - private state for test
    ws.state = ConnectionState.CONNECTING
    // @ts-expect-error - private connectToWebSocket for test
    await ws.connectToWebSocket()
    if (!lastSocket) {
      throw new Error("Expected MockWebSocket to be constructed")
    }
    return { ws, socket: lastSocket, args }
  }

  function getCloseLogCalls(spy: MockInstance): string[] {
    return spy.mock.calls
      .map(call => String(call[0]))
      .filter(message => message.includes("WebSocket onclose"))
  }

  async function closeAndCaptureLogs(event: {
    code: number
    reason: string
    wasClean: boolean
  }): Promise<{
    infoLogs: string[]
    warnLogs: string[]
    args: Args
    ws: WebsocketConnection
  }> {
    const { ws, socket, args } = await connectClient()
    vi.mocked(args.onConnectionStateChange).mockClear()
    vi.mocked(args.sendClientError).mockClear()
    const infoSpy = vi.spyOn(logger, "info").mockImplementation(() => {})
    const warnSpy = vi.spyOn(logger, "warn").mockImplementation(() => {})
    socket.dispatchClose(event)
    return {
      infoLogs: getCloseLogCalls(infoSpy),
      warnLogs: getCloseLogCalls(warnSpy),
      args,
      ws,
    }
  }

  it("logs a clean normal closure at info and does not send telemetry", async () => {
    const { infoLogs, warnLogs, args, ws } = await closeAndCaptureLogs({
      code: 1000,
      reason: "client shutdown",
      wasClean: true,
    })

    expect(infoLogs).toHaveLength(1)
    expect(infoLogs[0]).toContain("code=1000 (normal closure)")
    expect(infoLogs[0]).toContain('reason="client shutdown"')
    expect(infoLogs[0]).toContain("wasClean=true")
    expect(infoLogs[0]).toContain(`state=${ConnectionState.CONNECTING}`)
    expect(warnLogs).toHaveLength(0)
    expect(args.sendClientError).not.toHaveBeenCalled()
    expect(args.onConnectionStateChange).toHaveBeenCalledWith(
      ConnectionState.PINGING_SERVER,
      undefined
    )
    ws.disconnect()
  })

  it("logs an abnormal closure at warning with code, wasClean, and state", async () => {
    const { infoLogs, warnLogs, args, ws } = await closeAndCaptureLogs({
      code: 1006,
      reason: "",
      wasClean: false,
    })

    expect(warnLogs).toHaveLength(1)
    expect(warnLogs[0]).toContain("code=1006 (abnormal closure)")
    expect(warnLogs[0]).toContain(`reason="${MISSING_WEBSOCKET_CLOSE_REASON}"`)
    expect(warnLogs[0]).toContain("wasClean=false")
    expect(warnLogs[0]).toContain(`state=${ConnectionState.CONNECTING}`)
    expect(infoLogs).toHaveLength(0)
    expect(args.sendClientError).not.toHaveBeenCalled()
    expect(args.onConnectionStateChange).toHaveBeenCalledWith(
      ConnectionState.PINGING_SERVER,
      undefined
    )
    ws.disconnect()
  })

  it("uses a placeholder when the close reason is empty", async () => {
    const { warnLogs, args, ws } = await closeAndCaptureLogs({
      code: 1009,
      reason: "   ",
      wasClean: false,
    })

    expect(warnLogs).toHaveLength(1)
    expect(warnLogs[0]).toContain("code=1009 (message too big)")
    expect(warnLogs[0]).toContain(`reason="${MISSING_WEBSOCKET_CLOSE_REASON}"`)
    expect(args.sendClientError).not.toHaveBeenCalled()
    ws.disconnect()
  })

  it("redacts URLs and session IDs in the close reason and does not send telemetry", async () => {
    const sessionId = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    const { warnLogs, args, ws } = await closeAndCaptureLogs({
      code: 1011,
      reason: `failed at wss://app.example.com/stream session=${sessionId}`,
      wasClean: false,
    })

    expect(warnLogs).toHaveLength(1)
    expect(warnLogs[0]).toContain("code=1011 (internal server error)")
    expect(warnLogs[0]).toContain("[redacted]")
    expect(warnLogs[0]).not.toContain("wss://")
    expect(warnLogs[0]).not.toContain("app.example.com")
    expect(warnLogs[0]).not.toContain(sessionId)
    expect(args.sendClientError).not.toHaveBeenCalled()
    ws.disconnect()
  })
})

describe("WebsocketConnection state machine", () => {
  type SocketEventType = "open" | "message" | "close" | "error"
  type SocketListener = (event: unknown) => void

  class MockWebSocket {
    public binaryType = "blob"
    public readyState = 0
    public readonly send = vi.fn()
    private readonly listeners = new Map<string, SocketListener[]>()

    public addEventListener(type: string, listener: SocketListener): void {
      const existing = this.listeners.get(type) ?? []
      existing.push(listener)
      this.listeners.set(type, existing)
    }

    public dispatch(type: SocketEventType, event: unknown = {}): void {
      for (const listener of this.listeners.get(type) ?? []) {
        listener(event)
      }
    }

    public close(): void {
      this.readyState = 3
    }
  }

  const ABNORMAL_CLOSE_EVENT = { code: 1006, reason: "", wasClean: false }

  let originalWebSocket: typeof WebSocket
  let sockets: MockWebSocket[]
  let pingServerSpy: MockInstance

  function createMockWebSocket(): MockWebSocket {
    const socket = new MockWebSocket()
    sockets.push(socket)
    return socket
  }

  function stepFsm(
    ws: WebsocketConnection,
    event: FsmEvent,
    errMsg?: string
  ): void {
    // @ts-expect-error - private stepFsm for test
    ws.stepFsm(event, errMsg)
  }

  type SocketClient = {
    ws: WebsocketConnection
    socket: MockWebSocket
    args: Args
  }

  /** Creates a connection forced into `state`, with prior state changes cleared. */
  function createClientInState(state: ConnectionState): {
    ws: WebsocketConnection
    args: Args
  } {
    const args = createMockArgs()
    const ws = new WebsocketConnection(args)
    // @ts-expect-error - private state for test
    ws.state = state
    vi.mocked(args.onConnectionStateChange).mockClear()
    return { ws, args }
  }

  async function createConnectingClient(): Promise<SocketClient> {
    const { ws, args } = createClientInState(ConnectionState.CONNECTING)
    // @ts-expect-error - private connectToWebSocket for test
    await ws.connectToWebSocket()
    const socket = sockets.at(-1)
    if (!socket) {
      throw new Error("Expected MockWebSocket to be constructed")
    }
    pingServerSpy.mockClear()
    return { ws, socket, args }
  }

  async function createConnectedClient(): Promise<SocketClient> {
    const client = await createConnectingClient()
    client.socket.readyState = 1
    client.socket.dispatch("open")
    expect(client.args.onConnectionStateChange).toHaveBeenCalledWith(
      ConnectionState.CONNECTED,
      undefined
    )
    vi.mocked(client.args.onConnectionStateChange).mockClear()
    return client
  }

  function encodeForwardMsg(msg: ForwardMsg): ArrayBuffer {
    const bytes = ForwardMsg.encode(msg).finish()
    const copy = new Uint8Array(bytes.byteLength)
    copy.set(bytes)
    return copy.buffer
  }

  beforeEach(() => {
    vi.useFakeTimers()
    originalWebSocket = globalThis.WebSocket
    sockets = []
    globalThis.WebSocket = createMockWebSocket as unknown as typeof WebSocket

    pingServerSpy = vi
      .spyOn(
        WebsocketConnection.prototype as unknown as Record<
          string,
          () => Promise<void>
        >,
        "pingServer"
      )
      .mockResolvedValue(undefined)
  })

  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
    globalThis.WebSocket = originalWebSocket
    vi.restoreAllMocks()
  })

  it.each<{ state: ConnectionState; event: FsmEvent }>([
    { state: ConnectionState.INITIAL, event: "CONNECTION_SUCCEEDED" },
    { state: ConnectionState.CONNECTING, event: "SERVER_PING_SUCCEEDED" },
    { state: ConnectionState.CONNECTED, event: "CONNECTION_SUCCEEDED" },
    { state: ConnectionState.PINGING_SERVER, event: "CONNECTION_CLOSED" },
    { state: ConnectionState.STATIC_CONNECTED, event: "CONNECTION_CLOSED" },
  ])(
    "rejects $event while in $state without changing state",
    ({ state, event }) => {
      const { ws, args } = createClientInState(state)

      expect(() => stepFsm(ws, event)).toThrow(
        `Unsupported state transition.\nState: ${state}\nEvent: ${event}`
      )
      expect(args.onConnectionStateChange).not.toHaveBeenCalled()
      expect(args.sendClientError).not.toHaveBeenCalled()

      ws.disconnect()
    }
  )

  it.each([
    ConnectionState.INITIAL,
    ConnectionState.PINGING_SERVER,
    ConnectionState.CONNECTING,
    ConnectionState.CONNECTED,
    ConnectionState.STATIC_CONNECTED,
  ])("disconnects forever and reports a fatal error raised in %s", state => {
    const { ws, args } = createClientInState(state)

    stepFsm(ws, "FATAL_ERROR", "something broke")

    expect(args.sendClientError).toHaveBeenCalledWith(
      "Websocket connection fatal error encountered",
      "something broke",
      "Websocket Connection"
    )
    expect(args.onConnectionStateChange).toHaveBeenCalledTimes(1)
    expect(args.onConnectionStateChange).toHaveBeenCalledWith(
      ConnectionState.DISCONNECTED_FOREVER,
      { message: "something broke" }
    )
  })

  it("reports 'Unknown error' for a fatal error without a message", () => {
    const args = createMockArgs()
    const ws = new WebsocketConnection(args)

    stepFsm(ws, "FATAL_ERROR", "")

    expect(args.onConnectionStateChange).toHaveBeenCalledWith(
      ConnectionState.DISCONNECTED_FOREVER,
      { message: "Unknown error" }
    )
    expect(args.onConnectionStateChange).not.toHaveBeenCalledWith(
      ConnectionState.DISCONNECTED_FOREVER,
      { message: "" }
    )
  })

  it.each<FsmEvent>([
    "FATAL_ERROR",
    "CONNECTION_CLOSED",
    "SERVER_PING_SUCCEEDED",
  ])("discards %s once disconnected forever", event => {
    const args = createMockArgs()
    const ws = new WebsocketConnection(args)
    ws.disconnect()
    vi.mocked(args.onConnectionStateChange).mockClear()

    expect(() => stepFsm(ws, event, "late error")).not.toThrow()
    expect(args.onConnectionStateChange).not.toHaveBeenCalled()
    expect(args.sendClientError).not.toHaveBeenCalled()
  })

  it.each<{
    from: ConnectionState
    eventType: SocketEventType
    expectedClientErrors: string[]
  }>([
    {
      from: ConnectionState.CONNECTING,
      eventType: "error",
      expectedClientErrors: ["Websocket connection onerror triggered"],
    },
    {
      from: ConnectionState.CONNECTED,
      eventType: "error",
      expectedClientErrors: ["Websocket connection onerror triggered"],
    },
    {
      from: ConnectionState.CONNECTED,
      eventType: "close",
      expectedClientErrors: [],
    },
  ])(
    "returns to PINGING_SERVER and schedules a delayed health probe on socket $eventType while $from",
    async ({ from, eventType, expectedClientErrors }) => {
      const { ws, socket, args } =
        from === ConnectionState.CONNECTED
          ? await createConnectedClient()
          : await createConnectingClient()

      socket.dispatch(eventType, ABNORMAL_CLOSE_EVENT)

      expect(args.onConnectionStateChange).toHaveBeenCalledTimes(1)
      expect(args.onConnectionStateChange).toHaveBeenCalledWith(
        ConnectionState.PINGING_SERVER,
        undefined
      )
      expect(socket.readyState).toBe(3)
      expect(
        vi.mocked(args.sendClientError).mock.calls.map(([error]) => error)
      ).toEqual(expectedClientErrors)

      // The health probe is delayed by the reconnect backoff window.
      expect(pingServerSpy).not.toHaveBeenCalled()
      await vi.advanceTimersByTimeAsync(RECONNECT_BASE_RETRY_PERIOD_MS)
      expect(pingServerSpy).toHaveBeenCalledTimes(1)

      ws.disconnect()
    }
  )

  it("times out and retries when the socket is still connecting after the timeout", async () => {
    const { ws, socket, args } = await createConnectingClient()

    await vi.advanceTimersByTimeAsync(WEBSOCKET_TIMEOUT_MS - 1)
    expect(args.sendClientError).not.toHaveBeenCalled()
    expect(args.onConnectionStateChange).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(1)

    expect(args.sendClientError).toHaveBeenCalledWith(
      "Websocket connection timed out",
      "ws://localhost:1234/_stcore/stream timed out",
      "Websocket Connection"
    )
    expect(args.onConnectionStateChange).toHaveBeenCalledWith(
      ConnectionState.PINGING_SERVER,
      undefined
    )
    expect(socket.readyState).toBe(3)

    ws.disconnect()
  })

  it("does not time out once the socket has opened", async () => {
    const { ws, socket, args } = await createConnectedClient()

    await vi.advanceTimersByTimeAsync(WEBSOCKET_TIMEOUT_MS)

    expect(args.sendClientError).not.toHaveBeenCalled()
    expect(args.onConnectionStateChange).not.toHaveBeenCalled()
    expect(socket.readyState).toBe(1)

    ws.disconnect()
  })

  it.each<SocketEventType>(["open", "message", "close", "error"])(
    "ignores a %s event from a socket that has already been closed",
    async eventType => {
      const { ws, socket, args } = await createConnectedClient()
      socket.dispatch("close", ABNORMAL_CLOSE_EVENT)
      vi.mocked(args.onConnectionStateChange).mockClear()

      socket.dispatch(
        eventType,
        eventType === "message"
          ? { data: encodeForwardMsg(ForwardMsg.create()) }
          : ABNORMAL_CLOSE_EVENT
      )
      await vi.advanceTimersByTimeAsync(0)

      expect(args.onConnectionStateChange).not.toHaveBeenCalled()
      expect(args.sendClientError).not.toHaveBeenCalled()
      expect(args.onMessage).not.toHaveBeenCalled()

      ws.disconnect()
    }
  )

  it("forwards decoded frames from the socket to onMessage", async () => {
    const { ws, socket, args } = await createConnectedClient()

    const frame = encodeForwardMsg(
      ForwardMsg.fromObject({ hash: "frame-hash" })
    )
    socket.dispatch("message", { data: frame })
    await vi.advanceTimersByTimeAsync(0)

    expect(args.onMessage).toHaveBeenCalledTimes(1)
    expect(args.onMessage).toHaveBeenCalledWith(
      expect.objectContaining({ hash: "frame-hash" }),
      { byteLength: frame.byteLength }
    )
    expect(args.onConnectionStateChange).not.toHaveBeenCalled()

    ws.disconnect()
  })

  it("passes the sizes of a reference and its cached message to onMessage", async () => {
    const { ws, socket, args } = await createConnectedClient()

    const cachedMsg = ForwardMsg.fromObject({
      hash: "cached-hash",
      delta: { newElement: { text: { body: "x".repeat(1_000) } } },
      metadata: { cacheable: true },
    })
    const cachedFrame = encodeForwardMsg(cachedMsg)
    const refFrame = encodeForwardMsg(
      ForwardMsg.fromObject({
        refHash: "cached-hash",
        metadata: { cacheable: true },
      })
    )

    socket.dispatch("message", { data: cachedFrame })
    await vi.advanceTimersByTimeAsync(0)
    socket.dispatch("message", { data: refFrame })
    await vi.advanceTimersByTimeAsync(0)

    expect(args.onMessage).toHaveBeenCalledTimes(2)
    expect(vi.mocked(args.onMessage).mock.calls[0][1]).toEqual({
      byteLength: cachedFrame.byteLength,
    })
    const [resolvedMsg, refSize] = vi.mocked(args.onMessage).mock.calls[1]
    expect(resolvedMsg.hash).toBe("cached-hash")
    expect(refSize).toEqual({
      byteLength: refFrame.byteLength,
      cachedByteLength: cachedFrame.byteLength,
    })
    expect(refFrame.byteLength).toBeLessThan(cachedFrame.byteLength)

    ws.disconnect()
  })

  it("disconnects forever when a frame cannot be decoded", async () => {
    const { socket, args } = await createConnectedClient()

    // A lone varint continuation byte is a truncated protobuf message.
    socket.dispatch("message", { data: new Uint8Array([0xff]).buffer })
    await vi.advanceTimersByTimeAsync(0)

    expect(args.onConnectionStateChange).toHaveBeenCalledWith(
      ConnectionState.DISCONNECTED_FOREVER,
      {
        message: expect.stringContaining(
          "Failed to process a Websocket message"
        ),
      }
    )
    expect(args.onMessage).not.toHaveBeenCalled()
    expect(socket.readyState).toBe(3)
  })

  it("sends messages while connected and drops them once the socket is closed", async () => {
    const { ws, socket } = await createConnectedClient()

    ws.sendMessage({})
    expect(socket.send).toHaveBeenCalledTimes(1)

    socket.dispatch("close", ABNORMAL_CLOSE_EVENT)
    socket.send.mockClear()

    expect(() => ws.sendMessage({})).not.toThrow()
    expect(socket.send).not.toHaveBeenCalled()

    ws.disconnect()
  })

  it("refuses to open a second socket while one already exists", async () => {
    const { ws } = await createConnectingClient()

    // @ts-expect-error - private connectToWebSocket for test
    await expect(ws.connectToWebSocket()).rejects.toThrow(
      "Websocket already exists"
    )
    expect(sockets).toHaveLength(1)

    ws.disconnect()
  })

  it("refuses to arm a second connection timeout while one is pending", async () => {
    const { ws } = await createConnectingClient()
    // @ts-expect-error - private websocket for test
    ws.websocket = undefined

    // @ts-expect-error - private connectToWebSocket for test
    await expect(ws.connectToWebSocket()).rejects.toThrow(
      "WS timeout is already set"
    )

    ws.disconnect()
  })

  // clearTimeout is a no-op here so the guards in setConnectionTimeout and
  // schedulePingServer still run when a cancelled timer fires.
  describe("when clearTimeout fails to cancel a timer", () => {
    let clearTimeoutSpy: MockInstance

    beforeEach(() => {
      clearTimeoutSpy = vi
        .spyOn(globalThis, "clearTimeout")
        .mockImplementation(() => undefined)
    })

    afterEach(() => {
      clearTimeoutSpy.mockRestore()
    })

    it("does not probe the server when a stale reconnect timer fires after disconnect", async () => {
      const { ws, socket, args } = await createConnectedClient()
      socket.dispatch("close", ABNORMAL_CLOSE_EVENT)
      ws.disconnect()
      vi.mocked(args.onConnectionStateChange).mockClear()

      await vi.advanceTimersByTimeAsync(RECONNECT_BASE_RETRY_PERIOD_MS)

      expect(clearTimeoutSpy).toHaveBeenCalled()
      expect(pingServerSpy).not.toHaveBeenCalled()
      expect(args.onConnectionStateChange).not.toHaveBeenCalled()
    })

    it("does not let a replaced socket's connection timeout close the new socket", async () => {
      const { ws, socket, args } = await createConnectingClient()
      socket.dispatch("error")
      await vi.advanceTimersByTimeAsync(WEBSOCKET_TIMEOUT_MS / 2)

      stepFsm(ws, "SERVER_PING_SUCCEEDED")
      await vi.advanceTimersByTimeAsync(0)
      const newSocket = sockets.at(-1)
      expect(newSocket).not.toBe(socket)
      vi.mocked(args.onConnectionStateChange).mockClear()
      vi.mocked(args.sendClientError).mockClear()

      // The original socket's timeout fires now; the new socket is only
      // halfway through its own.
      await vi.advanceTimersByTimeAsync(WEBSOCKET_TIMEOUT_MS / 2)

      expect(newSocket?.readyState).toBe(0)
      expect(args.sendClientError).not.toHaveBeenCalled()
      expect(args.onConnectionStateChange).not.toHaveBeenCalled()

      // The new socket's own timeout fires now.
      await vi.advanceTimersByTimeAsync(WEBSOCKET_TIMEOUT_MS / 2)

      expect(args.sendClientError).toHaveBeenCalledWith(
        "Websocket connection timed out",
        "ws://localhost:1234/_stcore/stream timed out",
        "Websocket Connection"
      )
      expect(newSocket?.readyState).toBe(3)

      ws.disconnect()
    })

    it("ignores a connection timeout that fires after its handle was cleared", async () => {
      const { ws, socket, args } = await createConnectingClient()
      const warnSpy = vi
        .spyOn(getLogger("WebsocketConnection"), "warn")
        .mockImplementation(() => {})
      // @ts-expect-error - private wsConnectionTimeout for test
      ws.wsConnectionTimeout = undefined

      await vi.advanceTimersByTimeAsync(WEBSOCKET_TIMEOUT_MS)

      expect(warnSpy).toHaveBeenCalledWith("Timeout fired after cancellation")
      expect(socket.readyState).toBe(0)
      expect(args.sendClientError).not.toHaveBeenCalled()
      expect(args.onConnectionStateChange).not.toHaveBeenCalled()

      ws.disconnect()
    })
  })

  it("disconnects forever when a connection timeout fires without a socket", async () => {
    const { ws, args } = createClientInState(ConnectionState.CONNECTING)
    // @ts-expect-error - private setConnectionTimeout for test
    ws.setConnectionTimeout("ws://localhost:1234/_stcore/stream")

    await vi.advanceTimersByTimeAsync(WEBSOCKET_TIMEOUT_MS)

    expect(args.onConnectionStateChange).toHaveBeenCalledTimes(1)
    expect(args.onConnectionStateChange).toHaveBeenCalledWith(
      ConnectionState.DISCONNECTED_FOREVER,
      { message: "Null Websocket in setConnectionTimeout" }
    )
    expect(args.sendClientError).toHaveBeenCalledExactlyOnceWith(
      "Websocket connection fatal error encountered",
      "Null Websocket in setConnectionTimeout",
      "Websocket Connection"
    )
  })

  describe("ping cycle failures", () => {
    afterEach(() => {
      vi.mocked(doInitPings).mockReset()
    })

    /** Uses the real pingServer, with the next doInitPings call rejecting. */
    function rejectNextPing(reason: unknown): void {
      pingServerSpy.mockRestore()
      vi.mocked(doInitPings).mockReturnValueOnce({
        // eslint-disable-next-line @typescript-eslint/prefer-promise-reject-errors -- covers the String(reason) fallback for non-Error rejections
        promise: Promise.reject(reason),
        cancel: vi.fn(),
      })
    }

    it.each([
      { reason: new Error("ping exploded"), enableBypass: false },
      { reason: "ping exploded", enableBypass: false },
      { reason: new Error("ping exploded"), enableBypass: true },
      { reason: "ping exploded", enableBypass: true },
    ])(
      "disconnects forever on an unexpected rejection ($reason, enableBypass=$enableBypass)",
      async ({ reason, enableBypass }) => {
        rejectNextPing(reason)

        const args = createMockArgs({ enableBypass })
        const ws = new WebsocketConnection(args)
        await vi.advanceTimersByTimeAsync(0)

        expect(args.sendClientError).toHaveBeenCalledWith(
          "Websocket connection fatal error encountered",
          "ping exploded",
          "Websocket Connection"
        )
        expect(args.onConnectionStateChange).toHaveBeenCalledWith(
          ConnectionState.DISCONNECTED_FOREVER,
          { message: "ping exploded" }
        )
        expect(args.onConnectionStateChange).not.toHaveBeenCalledWith(
          ConnectionState.CONNECTED,
          undefined
        )

        ws.disconnect()
      }
    )

    it("stays in PINGING_SERVER without reporting an error when the ping is cancelled", async () => {
      rejectNextPing(new PingCancelledError())

      const args = createMockArgs()
      const ws = new WebsocketConnection(args)
      await vi.advanceTimersByTimeAsync(0)

      expect(args.onConnectionStateChange).toHaveBeenCalledTimes(1)
      expect(args.onConnectionStateChange).toHaveBeenCalledWith(
        ConnectionState.PINGING_SERVER,
        undefined
      )
      expect(args.sendClientError).not.toHaveBeenCalled()

      ws.disconnect()
    })
  })
})
