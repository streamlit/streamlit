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

import { act } from "react"

import {
  render,
  type RenderResult,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import userEvent, {
  PointerEventsCheckLevel,
} from "@testing-library/user-event"
import { cloneDeep } from "lodash-es"
import type { Mock, MockInstance } from "vitest"

import {
  getMenuLabels,
  openMenu,
} from "@streamlit/app/src/components/MainMenu/mainMenuTestHelpers"
import { MetricsManager } from "@streamlit/app/src/MetricsManager"
import ScreenCastRecorder from "@streamlit/app/src/util/ScreenCastRecorder"
import {
  type AppConnectionManager,
  ConnectionManager,
  type ConnectionManagerProps,
  ConnectionState,
  DefaultStreamlitEndpoints,
  type ErrorDetails,
  mockEndpoints,
  type ReceivedMessageSize,
} from "@streamlit/connection"
import {
  AppRoot,
  BackendOperationClient,
  type CachedTheme,
  CONNECTION_CLOSED_MESSAGE,
  CUSTOM_THEME_AUTO_NAME,
  CUSTOM_THEME_DARK_NAME,
  CUSTOM_THEME_LIGHT_NAME,
  CUSTOM_THEME_NAME,
  darkTheme,
  FileUploadClient,
  getDefaultTheme,
  getHostSpecifiedTheme,
  HOST_COMM_VERSION,
  HostCommunicationManager,
  type IHostToGuestMessage,
  isEmbed,
  isToolbarDisplayed,
  lightTheme,
  LocalStore,
  mockSessionInfoProps,
  RootStyleProvider,
  ScriptRunState,
  SessionInfo,
  toastQueue,
  toExportedTheme,
  WidgetStateManager,
  WindowDimensionsProvider,
} from "@streamlit/lib"
import { mockWindowLocation } from "@streamlit/lib/testing"
import {
  type AuthRedirect,
  type AutoRerun,
  type BackendOperationResponse,
  Config,
  CustomThemeConfig,
  type Delta,
  type Element,
  Exception,
  type FileURLsResponse,
  ForwardMsg,
  ForwardMsgMetadata,
  GitInfo,
  type Logo,
  Navigation,
  type NewSession,
  type PageConfig,
  type PageInfo,
  type PageNotFound,
  type PageProfile,
  type ParentMessage,
  type RunIdentity,
  SessionEvent,
  type SessionStatus,
  type StopAutoRerun,
  TextInput,
} from "@streamlit/protobuf"

import { App, LOG, type Props } from "./App"
import { SKILLS_NUDGE_SNOOZED_AT_KEY } from "./components/SkillsNudgeToast/skillsNudge"
import { showDevelopmentOptions } from "./showDevelopmentOptions"

// Mock StreamlitConfig using global mock state (see vitest.setup.ts)
vi.mock("@streamlit/utils", async () => {
  const actual = await vi.importActual("@streamlit/utils")

  // Create a new object with the getter defined properly
  // We must use Object.defineProperty to ensure the getter works correctly
  const mocked = { ...actual }
  Object.defineProperty(mocked, "StreamlitConfig", {
    get() {
      return globalThis.__mockStreamlitConfig
    },
    configurable: true,
    enumerable: true,
  })

  return mocked
})

vi.mock("@streamlit/lib", async () => {
  const actualLib = await vi.importActual("@streamlit/lib")
  return {
    ...actualLib,
    isEmbed: vi.fn(),
    isToolbarDisplayed: vi.fn(),
  }
})

vi.mock("@streamlit/connection", async () => {
  const actualModule = await vi.importActual("@streamlit/connection")

  const MockedClass = vi.fn().mockImplementation(function (
    this: ConnectionManager,
    props: never
  ) {
    return {
      props,
      connect: vi.fn(),
      isConnected: vi.fn(),
      disconnect: vi.fn(),
      sendMessage: vi.fn(),
      incrementMessageCacheRunCount: vi.fn(),
      advertiseMessageHashes: vi.fn(),
      onHeartbeatSent: vi.fn(),
      onHeartbeatAckReceived: vi.fn(),
      getBaseUriParts() {
        return {
          pathname: "/",
          hostname: "",
          port: "8501",
        } as URL
      },
    }
  })

  const MockedEndpoints = vi.fn().mockImplementation(function (this: never) {
    return mockEndpoints()
  })

  // Mock isHostConfigBypassEnabled with validation logic that matches the real implementation.
  // This is necessary to read from globalThis.__mockStreamlitConfig
  // NOTE: Keep this in sync with the actual implementation in connection/src/utils.ts
  // to avoid test drift. The validation must check:
  // 1. BACKEND_BASE_URL exists
  // 2. allowedOrigins is a non-empty array of non-empty strings
  // 3. useExternalAuthToken is a boolean
  const mockIsHostConfigBypassEnabled = vi.fn((): boolean => {
    const config = globalThis.__mockStreamlitConfig
    const hostConfig = config?.HOST_CONFIG
    if (!hostConfig) return false

    const { allowedOrigins, useExternalAuthToken } = hostConfig

    return (
      Boolean(config?.BACKEND_BASE_URL) &&
      Array.isArray(allowedOrigins) &&
      allowedOrigins.length > 0 &&
      allowedOrigins.every(
        origin => typeof origin === "string" && origin.length > 0
      ) &&
      typeof useExternalAuthToken === "boolean"
    )
  })

  return {
    ...actualModule,
    ConnectionManager: MockedClass,
    DefaultStreamlitEndpoints: MockedEndpoints,
    isHostConfigBypassEnabled: mockIsHostConfigBypassEnabled,
  }
})

// Type each mock from the already-imported class. `typeof import()` is
// forbidden by `consistent-type-imports` (`disallowTypeAnnotations`), and
// app tests cannot `import type * as` from `~lib/*`.
vi.mock("~lib/SessionInfo", async () => {
  const actualModule = await vi.importActual<{
    SessionInfo: typeof SessionInfo
  }>("~lib/SessionInfo")

  const MockedClass = vi.fn().mockImplementation(function (this: SessionInfo) {
    return new actualModule.SessionInfo()
  })

  // Preserve the static helper while allowing it to be spied on in tests.
  // @ts-expect-error - mock constructor has no SessionInfo statics
  MockedClass.propsFromNewSessionMessage = vi
    .fn()
    .mockImplementation(actualModule.SessionInfo.propsFromNewSessionMessage)

  return {
    ...actualModule,
    SessionInfo: MockedClass,
  }
})

vi.mock("~lib/hostComm/HostCommunicationManager", async () => {
  const actualModule = await vi.importActual<{
    default: typeof HostCommunicationManager
  }>("~lib/hostComm/HostCommunicationManager")

  const MockedClass = vi.fn().mockImplementation(function (
    this: HostCommunicationManager,
    ...props: ConstructorParameters<typeof actualModule.default>
  ) {
    const hostCommunicationMgr = new actualModule.default(...props)
    vi.spyOn(hostCommunicationMgr, "sendMessageToHost")
    vi.spyOn(hostCommunicationMgr, "sendMessageToSameOriginHost")
    vi.spyOn(hostCommunicationMgr, "setAllowedOrigins")
    return hostCommunicationMgr
  })

  return {
    __esModule: true,
    ...actualModule,
    default: MockedClass,
  }
})

vi.mock("~lib/WidgetStateManager", async () => {
  const actualModule = await vi.importActual<{
    WidgetStateManager: typeof WidgetStateManager
  }>("~lib/WidgetStateManager")

  const MockedClass = vi.fn().mockImplementation(function (
    this: WidgetStateManager,
    ...props: ConstructorParameters<typeof actualModule.WidgetStateManager>
  ) {
    const widgetStateManager = new actualModule.WidgetStateManager(...props)

    vi.spyOn(widgetStateManager, "sendUpdateWidgetsMessage")

    return widgetStateManager
  })

  return {
    ...actualModule,
    WidgetStateManager: MockedClass,
  }
})

vi.mock("@streamlit/app/src/MetricsManager", async () => {
  const actualModule = await vi.importActual<{
    MetricsManager: typeof MetricsManager
  }>("@streamlit/app/src/MetricsManager")

  const MockedClass = vi.fn().mockImplementation(function (
    this: MetricsManager,
    ...props: ConstructorParameters<typeof actualModule.MetricsManager>
  ) {
    const metricsMgr = new actualModule.MetricsManager(...props)
    vi.spyOn(metricsMgr, "enqueue")
    vi.spyOn(metricsMgr, "setMetricsConfig")
    return metricsMgr
  })

  return {
    ...actualModule,
    MetricsManager: MockedClass,
  }
})

vi.mock("~lib/FileUploadClient", async () => {
  const actualModule = await vi.importActual<{
    FileUploadClient: typeof FileUploadClient
  }>("~lib/FileUploadClient")

  const MockedClass = vi.fn().mockImplementation(function (
    this: FileUploadClient,
    ...props: ConstructorParameters<typeof actualModule.FileUploadClient>
  ) {
    return new actualModule.FileUploadClient(...props)
  })

  return {
    ...actualModule,
    FileUploadClient: MockedClass,
  }
})

const getProps = (extend?: Partial<Props>): Props => ({
  screenCast: {
    currentState: "OFF",
    toggleRecordAudio: vi.fn(),
    startRecording: vi.fn(),
    stopRecording: vi.fn(),
  },
  theme: {
    activeTheme: lightTheme,
    availableThemes: [],
    setTheme: vi.fn(),
    addThemes: vi.fn(),
    setFonts: vi.fn(),
    setImportedTheme: vi.fn(),
  },
  streamlitExecutionStartedAt: 100,
  isMobileViewport: false,
  ...extend,
})

const NEW_SESSION_JSON: NewSession.$Properties = {
  name: "scriptName",
  config: {
    gatherUsageStats: false,
    maxCachedMessageAge: 0,
    allowRunOnSave: false,
    hideSidebarNav: false,
    hideTopBar: false,
  },
  customTheme: {
    primaryColor: "red",
    fontFaces: [],
  },
  initialize: {
    userInfo: {
      installationId: "installationId",
      installationIdV3: "installationIdV3",
      installationIdV4: "mockInstallationIdV4",
    },
    environmentInfo: {
      streamlitVersion: "streamlitVersion",
      pythonVersion: "pythonVersion",
    },
    sessionStatus: {
      runOnSave: false,
      scriptIsRunning: true,
    },
    sessionId: "sessionId",
    isHello: false,
  },
  appPages: [
    {
      pageScriptHash: "page_script_hash",
      pageName: "streamlit app",
      urlPathname: "streamlit_app",
    },
  ],
  pageScriptHash: "page_script_hash",
  mainScriptPath: "path/to/file.py",
  mainScriptHash: "page_hash",
}

const RUN_IDENTITY_JSON: RunIdentity.$Properties = {
  scriptRunId: "script_run_id",
  fragmentIds: [],
}

const NAVIGATION_JSON: Navigation.$Properties = {
  appPages: [
    {
      pageScriptHash: "page_script_hash",
      pageName: "streamlit app",
      urlPathname: "streamlit_app",
      isDefault: true,
    },
  ],
  pageScriptHash: "page_script_hash",
  position: Navigation.Position.SIDEBAR,
  sections: [],
}

vi.mock("iframe-resizer/js/iframeResizer.contentWindow", () => ({}))

// Prevent "moment-timezone requires moment" exception when mocking "moment".
vi.mock("moment-timezone", () => ({ default: vi.fn() }))
vi.mock("moment", () => ({
  default: vi.fn().mockImplementation(() => ({
    format: () => "date",
  })),
}))

// Mock needed for Block.tsx
class ResizeObserver {
  observe(): void {}

  unobserve(): void {}

  disconnect(): void {}
}
window.ResizeObserver = ResizeObserver

function renderApp(props: Props): RenderResult {
  return render(
    <RootStyleProvider theme={getDefaultTheme()}>
      <WindowDimensionsProvider>
        <App {...props} />
      </WindowDimensionsProvider>
    </RootStyleProvider>
  )
}

function getStoredValue<T>(
  // At runtime, vi.mock() adds a `.mock` property to the class constructor.
  // We accept `unknown` and use vi.mocked() internally to access it safely.
  Type: unknown
): T {
  const mocked = vi.mocked(Type as (...args: unknown[]) => T)
  const last = mocked.mock.results.at(-1)
  if (!last) {
    throw new Error("Expected a mock result")
  }
  return last.value as T
}

function getMockConnectionManager(isConnected = false): ConnectionManager {
  const connectionManager =
    getStoredValue<ConnectionManager>(ConnectionManager)
  // @ts-expect-error - isConnected is not typed as a vitest mock
  connectionManager.isConnected.mockImplementation(() => isConnected)

  return connectionManager
}

function getMockConnectionManagerProp(
  propName: string
): (...args: unknown[]) => void {
  // @ts-expect-error - connectionManager.props is private
  return getStoredValue<ConnectionManager>(ConnectionManager).props[propName]
}

type DeltaWithElement = Omit<Delta, "fragmentId" | "newElement" | "toJSON"> & {
  newElement: Omit<Element, "toJSON">
}

type ForwardMsgType =
  | boolean // the type of heartbeatAck is just boolean
  | DeltaWithElement
  | ForwardMsg.ScriptFinishedStatus
  | AuthRedirect.$Properties
  | AutoRerun.$Properties
  | BackendOperationResponse.$Properties
  | FileURLsResponse.$Properties
  | GitInfo.$Properties
  | Logo.$Properties
  | Navigation.$Properties
  | NewSession.$Properties
  | PageConfig.$Properties
  | PageInfo.$Properties
  | ParentMessage.$Properties
  | PageNotFound.$Properties
  | PageProfile.$Properties
  | StopAutoRerun.$Properties
  | Omit<SessionEvent, "toJSON">
  | Omit<SessionStatus, "toJSON">

function sendForwardMessage(
  type: keyof ForwardMsg,
  message: ForwardMsgType,
  metadata: ForwardMsgMetadata.$Properties | null = null,
  size?: ReceivedMessageSize
): void {
  act(() => {
    const fwMessage = new ForwardMsg()
    // @ts-expect-error - message union is not assignable to the indexed ForwardMsg field
    fwMessage[type] = cloneDeep(message)
    if (metadata) {
      fwMessage.metadata = new ForwardMsgMetadata(cloneDeep(metadata))
    }

    getMockConnectionManagerProp("onMessage")(fwMessage, size)
  })
}

/** Sends a newSession message whose run identity is in its metadata. */
function sendNewSession(
  newSession: NewSession.$Properties,
  run: RunIdentity.$Properties = RUN_IDENTITY_JSON
): void {
  sendForwardMessage("newSession", newSession, { run })
}

/**
 * Sends a script_finished message for the given run. Pass null to send a
 * finish without run identity.
 */
function sendScriptFinished(
  status: ForwardMsg.ScriptFinishedStatus,
  run: RunIdentity.$Properties | null = RUN_IDENTITY_JSON
): void {
  sendForwardMessage("scriptFinished", status, run ? { run } : null)
}

/**
 * Sends the finish of a run that stopped in its widget callbacks, with the
 * fragments whose bodies ran in them.
 */
function sendFinishedInCallbacks(
  run: RunIdentity.$Properties,
  fragmentIdsRunInCallbacks: string[] = []
): void {
  sendForwardMessage(
    "scriptFinished",
    ForwardMsg.ScriptFinishedStatus.FINISHED_IN_CALLBACKS,
    { run, delivery: { fragmentIdsRunInCallbacks } }
  )
}

async function openCacheModal(): Promise<void> {
  const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
  await user.keyboard("c")

  expect(
    screen.getByText(
      "Are you sure you want to clear the app's function caches?"
    )
  ).toBeInTheDocument()

  await act(async () => {
    await vi.advanceTimersByTimeAsync(0)
  })
}

/**
 * Advances fake timers when active so userEvent delays don't hang under
 * vi.useFakeTimers(). Passed as userEvent.setup({ advanceTimers }).
 */
function advanceUserEventTimers(delay: number): void {
  if (vi.isFakeTimers()) {
    vi.advanceTimersByTime(delay)
  }
}

describe("App", () => {
  beforeEach(() => {
    // @ts-expect-error - prerenderReady is missing from Window
    window.prerenderReady = false
    vi.clearAllMocks()
  })

  it("renders without crashing", () => {
    renderApp(getProps())

    expect(screen.getByTestId("stApp")).toBeInTheDocument()
  })

  it("calls connectionManager.disconnect() when unmounting", () => {
    const { unmount } = renderApp(getProps())

    unmount()

    expect(getMockConnectionManager().disconnect).toHaveBeenCalled()
  })

  it("correctly sets the data-test-script-state attribute", async () => {
    renderApp(getProps())

    expect(screen.getByTestId("stApp")).toHaveAttribute(
      "data-test-script-state",
      "initial"
    )

    sendNewSession(NEW_SESSION_JSON)

    sendForwardMessage("sessionStatusChanged", {
      runOnSave: false,
      scriptIsRunning: true,
    })

    await waitFor(() => {
      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-script-state",
        ScriptRunState.RUNNING
      )
    })

    sendForwardMessage("sessionStatusChanged", {
      runOnSave: false,
      scriptIsRunning: false,
    })

    expect(screen.getByTestId("stApp")).toHaveAttribute(
      "data-test-script-state",
      ScriptRunState.NOT_RUNNING
    )

    sendForwardMessage("sessionEvent", {
      type: "scriptCompilationException",
    })

    expect(screen.getByTestId("stApp")).toHaveAttribute(
      "data-test-script-state",
      ScriptRunState.COMPILATION_ERROR
    )
  })

  it("closes the script compile error dialog once the script runs again", () => {
    renderApp(getProps())
    sendForwardMessage(
      "sessionEvent",
      SessionEvent.create({
        scriptCompilationException: Exception.create({
          message: "invalid syntax",
        }),
      })
    )
    expect(screen.getByRole("dialog")).toHaveTextContent("invalid syntax")

    sendForwardMessage("sessionStatusChanged", {
      runOnSave: false,
      scriptIsRunning: false,
    })
    expect(screen.getByRole("dialog")).toHaveTextContent("invalid syntax")

    sendForwardMessage("sessionStatusChanged", {
      runOnSave: false,
      scriptIsRunning: true,
    })
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  })

  it("does not fade stale elements while an element is in fullscreen", async () => {
    const user = userEvent.setup()
    const staleStyle = { opacity: getDefaultTheme().emotion.opacities.stale }
    renderApp(getProps())
    sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_1", fragmentIds: [] })
    sendForwardMessage(
      "delta",
      {
        type: "newElement",
        newElement: {
          type: "imgs",
          imgs: { imgs: [{ url: "/media/cat.png", alt: "cat" }] },
        },
      },
      { deltaPath: [0, 0] }
    )
    await screen.findByRole("img", { name: "cat" })

    // A new run makes the image stale until the run sends it again.
    sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_2", fragmentIds: [] })
    sendForwardMessage("sessionStatusChanged", {
      runOnSave: false,
      scriptIsRunning: true,
    })
    const container = screen.getByTestId("stElementContainer")
    expect(container).toHaveAttribute("data-stale", "true")
    expect(container).toHaveStyle(staleStyle)

    await user.click(screen.getByRole("button", { name: /^Fullscreen/ }))
    expect(container).toHaveAttribute("data-stale", "true")
    expect(container).not.toHaveStyle(staleStyle)

    await user.click(screen.getByRole("button", { name: /^Close fullscreen/ }))
    expect(container).toHaveStyle(staleStyle)
  })

  it("disables a form's submit button while a file in that form uploads", async () => {
    renderApp(getProps())
    act(() => {
      getMockConnectionManagerProp("connectionStateChanged")(
        ConnectionState.CONNECTED
      )
    })
    sendNewSession(NEW_SESSION_JSON)
    ;["form_a", "form_b"].forEach((formId, index) => {
      sendForwardMessage(
        "delta",
        {
          type: "addBlock",
          addBlock: { form: { formId }, allowEmpty: true },
        } as unknown as DeltaWithElement,
        { deltaPath: [0, index] }
      )
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "button",
            button: {
              id: `submit_${formId}`,
              label: `Submit ${formId}`,
              formId,
              isFormSubmitter: true,
            },
          },
        },
        { deltaPath: [0, index, 0] }
      )
    })
    const submitA = await screen.findByRole("button", {
      name: "Submit form_a",
    })
    const submitB = await screen.findByRole("button", {
      name: "Submit form_b",
    })
    expect(submitA).toBeEnabled()

    const pendingUpload = Promise.withResolvers<void>()
    const endpoints = getStoredValue<ReturnType<typeof mockEndpoints>>(
      DefaultStreamlitEndpoints
    )
    vi.mocked(endpoints.uploadFileUploaderFile).mockReturnValue(
      pendingUpload.promise
    )
    let upload: Promise<void> | undefined
    act(() => {
      upload = getStoredValue<FileUploadClient>(FileUploadClient).uploadFile(
        { id: "uploader", formId: "form_a" },
        "/upload/file1",
        new File([""], "file1.txt")
      )
    })
    expect(submitA).toBeDisabled()
    expect(submitB).toBeEnabled()

    await act(async () => {
      pendingUpload.resolve()
      await upload
    })
    expect(submitA).toBeEnabled()
  })

  describe("backend overrides", () => {
    it("applies a connection state reported while the connection manager is created", () => {
      const consoleErrorSpy = vi
        .spyOn(console, "error")
        .mockImplementation(() => {})

      try {
        renderApp({
          ...getProps(),
          createConnectionManager: props => {
            props.connectionStateChanged(ConnectionState.CONNECTING)
            return new ConnectionManager(props)
          },
        })

        expect(screen.getByTestId("stApp")).toHaveAttribute(
          "data-test-connection-state",
          ConnectionState.CONNECTING
        )
        // React reports a flushSync call during mount through console.error.
        expect(consoleErrorSpy).not.toHaveBeenCalled()
      } finally {
        consoleErrorSpy.mockRestore()
      }
    })

    it("uses the host's connection manager and endpoints", () => {
      const endpoints = mockEndpoints()
      const connectionManager: AppConnectionManager = {
        isConnected: vi.fn(() => true),
        getBaseUriParts: vi.fn(() => new URL("http://localhost/")),
        sendMessage: vi.fn(),
        incrementMessageCacheRunCount: vi.fn(),
        advertiseMessageHashes: vi.fn(() => []),
        disconnect: vi.fn(),
        onHeartbeatSent: vi.fn(),
        onHeartbeatAckReceived: vi.fn(),
      }
      const createEndpoints = vi.fn(() => endpoints)
      const createConnectionManager = vi.fn(
        (_props: ConnectionManagerProps) => connectionManager
      )

      renderApp({ ...getProps(), createConnectionManager, createEndpoints })

      expect(ConnectionManager).not.toHaveBeenCalled()
      expect(DefaultStreamlitEndpoints).not.toHaveBeenCalled()
      expect(createEndpoints).toHaveBeenCalledTimes(1)
      expect(createConnectionManager).toHaveBeenCalledTimes(1)

      const props = createConnectionManager.mock.calls[0][0]
      expect(props.endpoints).toBe(endpoints)

      act(() => {
        props.connectionStateChanged(ConnectionState.CONNECTED)
      })
      expect(connectionManager.sendMessage).toHaveBeenCalled()
    })
  })

  describe("streamlit server version changes", () => {
    let prevWindowLocation: Location

    beforeEach(() => {
      prevWindowLocation = window.location
    })
    afterEach(() => {
      Object.defineProperty(window, "location", {
        value: prevWindowLocation,
        writable: true,
        configurable: true,
      })
    })

    it("triggers page reload", () => {
      renderApp(getProps())

      // A HACK to mock `window.location.reload`.
      // NOTE: The mocking must be done after mounting, but before `handleMessage` is called.
      // @ts-expect-error - location is required, so delete is a type error
      delete window.location
      // @ts-expect-error - partial Location is not assignable to string & Location
      window.location = { reload: vi.fn() }

      // Ensure SessionInfo is initialized
      const sessionInfo = getStoredValue<SessionInfo>(SessionInfo)
      sessionInfo.setCurrent(
        mockSessionInfoProps({ streamlitVersion: "oldStreamlitVersion" })
      )
      expect(sessionInfo.isSet).toBe(true)

      sendNewSession({
        config: {},
        initialize: {
          environmentInfo: {
            streamlitVersion: "newStreamlitVersion",
          },
          sessionId: "sessionId",
          userInfo: {},
          sessionStatus: {},
        },
      })

      expect(window.location.reload).toHaveBeenCalled()
    })

    it("does not trigger page reload if version has not changed", () => {
      renderApp(getProps())

      // A HACK to mock `window.location.reload`.
      // NOTE: The mocking must be done after mounting, but before `handleMessage` is called.
      // @ts-expect-error - location is required, so delete is a type error
      delete window.location
      // @ts-expect-error - partial Location is not assignable to string & Location
      window.location = { reload: vi.fn() }

      // Ensure SessionInfo is initialized
      const sessionInfo = getStoredValue<SessionInfo>(SessionInfo)
      sessionInfo.setCurrent(
        mockSessionInfoProps({ streamlitVersion: "oldStreamlitVersion" })
      )
      expect(sessionInfo.isSet).toBe(true)

      sendNewSession({
        config: {},
        initialize: {
          environmentInfo: {
            streamlitVersion: "oldStreamlitVersion",
          },
          sessionId: "sessionId",
          userInfo: {},
          sessionStatus: {},
        },
      })

      expect(window.location.reload).not.toHaveBeenCalled()
    })
  })

  describe("streamlit server version changes using hardcoded streamlit client version to detect version mismatch", () => {
    let prevWindowLocation: Location

    beforeEach(() => {
      prevWindowLocation = window.location

      globalThis.__mockStreamlitConfig.ENABLE_RELOAD_BASED_ON_HARDCODED_STREAMLIT_VERSION = true
    })

    afterEach(() => {
      Object.defineProperty(window, "location", {
        value: prevWindowLocation,
        writable: true,
        configurable: true,
      })

      globalThis.__mockStreamlitConfig = {}

      // @ts-expect-error - PACKAGE_METADATA is a declared const
      PACKAGE_METADATA = {
        version: "tbd",
      }
    })

    it("triggers page reload", () => {
      renderApp(getProps())

      // A HACK to mock `window.location.reload`.
      // NOTE: The mocking must be done after mounting, but before `handleMessage` is called.
      // @ts-expect-error - location is required, so delete is a type error
      delete window.location
      // @ts-expect-error - partial Location is not assignable to string & Location
      window.location = { reload: vi.fn() }

      // @ts-expect-error - PACKAGE_METADATA is a declared const
      PACKAGE_METADATA = {
        version: "oldStreamlitVersion",
      }

      sendNewSession({
        config: {},
        initialize: {
          environmentInfo: {
            streamlitVersion: "newStreamlitVersion",
          },
          sessionId: "sessionId",
          userInfo: {},
          sessionStatus: {},
        },
      })

      expect(window.location.reload).toHaveBeenCalled()
    })

    it("does not trigger page reload if version has not changed", () => {
      renderApp(getProps())

      // A HACK to mock `window.location.reload`.
      // NOTE: The mocking must be done after mounting, but before `handleMessage` is called.
      // @ts-expect-error - location is required, so delete is a type error
      delete window.location
      // @ts-expect-error - partial Location is not assignable to string & Location
      window.location = { reload: vi.fn() }

      // @ts-expect-error - PACKAGE_METADATA is a declared const
      PACKAGE_METADATA = {
        version: "oldStreamlitVersion",
      }

      sendNewSession({
        config: {},
        initialize: {
          environmentInfo: {
            streamlitVersion: "oldStreamlitVersion",
          },
          sessionId: "sessionId",
          userInfo: {},
          sessionStatus: {},
        },
      })

      expect(window.location.reload).not.toHaveBeenCalled()
    })
  })

  it("sends updateReport to our metrics manager", () => {
    renderApp(getProps())

    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)

    sendNewSession(NEW_SESSION_JSON)

    expect(metricsManager.enqueue).toHaveBeenCalledWith("updateReport")
  })

  it("adds the messages received for the run to the pageProfile event", () => {
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    const newSession = {
      ...NEW_SESSION_JSON,
      config: { ...NEW_SESSION_JSON.config, gatherUsageStats: true },
    }

    sendForwardMessage(
      "newSession",
      newSession,
      { run: RUN_IDENTITY_JSON },
      { byteLength: 2_000 }
    )
    sendForwardMessage("pageConfigChanged", {}, null, {
      byteLength: 40,
      cachedByteLength: 30_000,
    })
    sendForwardMessage("pageProfile", {}, null, { byteLength: 60 })

    expect(metricsManager.enqueue).toHaveBeenCalledWith(
      "pageProfile",
      expect.objectContaining({
        receivedMessages: {
          bytes: 2_100,
          cachedBytes: 30_000,
        },
      })
    )

    // The next run counts only its own messages.
    sendForwardMessage("pageConfigChanged", {}, null, { byteLength: 9_999 })
    sendForwardMessage(
      "newSession",
      newSession,
      { run: RUN_IDENTITY_JSON },
      { byteLength: 1_500 }
    )
    sendForwardMessage("pageProfile", {}, null, { byteLength: 50 })

    expect(metricsManager.enqueue).toHaveBeenLastCalledWith(
      "pageProfile",
      expect.objectContaining({
        receivedMessages: {
          bytes: 1_550,
          cachedBytes: 0,
        },
      })
    )
  })

  describe("URL and embed state in the pageProfile event", () => {
    const originalUrl = window.location.href
    const originalParent = window.parent

    const sendPageProfile = (): MetricsManager => {
      const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
      // Avoid fetching the metrics config and delivering test events.
      metricsManager.setMetricsConfig("off")
      sendForwardMessage(
        "newSession",
        {
          ...NEW_SESSION_JSON,
          config: { ...NEW_SESSION_JSON.config, gatherUsageStats: true },
        },
        { run: RUN_IDENTITY_JSON }
      )
      sendForwardMessage("pageProfile", {}, null)
      return metricsManager
    }

    afterEach(() => {
      window.parent = originalParent
      Reflect.deleteProperty(window, "iFrameResizer")
      window.history.replaceState(null, "", originalUrl)
    })

    it("reports a top-level app as not embedded", () => {
      // `?embed=true` alone does not set the `isEmbed` metric, which tracks
      // whether the app runs in an iframe.
      window.history.replaceState(
        null,
        "",
        "/?embed=true&embed_options=dark_theme&utm_medium=oembed&token=secret"
      )
      renderApp(getProps())

      const metricsManager = sendPageProfile()

      expect(metricsManager.enqueue).toHaveBeenLastCalledWith(
        "pageProfile",
        expect.objectContaining({
          isEmbed: false,
          embedOptions: ["dark_theme"],
          isOembed: true,
        })
      )
    })

    it("reports an app in an iframe as embedded, without query params", () => {
      // @ts-expect-error - parent is typed as Window, not a partial
      window.parent = { postMessage: vi.fn() }
      renderApp(getProps())

      const metricsManager = sendPageProfile()

      expect(metricsManager.enqueue).toHaveBeenLastCalledWith(
        "pageProfile",
        expect.objectContaining({
          isEmbed: true,
          embedOptions: [],
          isOembed: false,
        })
      )
    })

    it("reports the length of the full URL before it is stripped", () => {
      window.history.replaceState(
        null,
        "",
        `/page?token=${"a".repeat(100)}#section`
      )
      renderApp(getProps())

      const metricsManager = sendPageProfile()

      expect(metricsManager.enqueue).toHaveBeenLastCalledWith(
        "pageProfile",
        expect.objectContaining({ pageUrlLength: window.location.href.length })
      )
      expect(window.location.href.length).toBeGreaterThan(100)
    })

    it("keeps the oEmbed state after the URL changes", () => {
      window.history.replaceState(null, "", "/?utm_medium=oembed")
      renderApp(getProps())
      const metricsManager = sendPageProfile()

      window.history.replaceState(null, "", "/")
      sendForwardMessage("pageProfile", {}, null)

      expect(metricsManager.enqueue).toHaveBeenLastCalledWith(
        "pageProfile",
        expect.objectContaining({ isOembed: true })
      )
    })
  })

  it("reruns when the user presses 'r'", async () => {
    const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
    renderApp(getProps())

    getMockConnectionManager(true)

    const widgetStateManager =
      getStoredValue<WidgetStateManager>(WidgetStateManager)
    expect(widgetStateManager.sendUpdateWidgetsMessage).not.toHaveBeenCalled()

    await user.keyboard("r")

    expect(widgetStateManager.sendUpdateWidgetsMessage).toHaveBeenCalled()
  })

  describe("App.handleNewSession", () => {
    const makeAppWithElements = async (): Promise<void> => {
      vi.useFakeTimers({ shouldAdvanceTime: true })
      renderApp(getProps())

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      // Add an element to the screen
      // Need to set the script to running
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })

      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("navigation", {
        appPages: [
          {
            pageScriptHash: "page_script_hash",
            pageName: "streamlit app",
            urlPathname: "streamlit_app",
            isDefault: true,
          },
        ],
        pageScriptHash: "page_script_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: {
              body: "Here is some text",
              help: "",
            },
          },
        },
        { deltaPath: [0, 0], activeScriptHash: "hash1" }
      )

      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: {
              body: "Here is some more text",
              help: "",
            },
          },
        },
        { deltaPath: [0, 1], activeScriptHash: "hash1" }
      )

      // Delta Messages handle on a timer, so we make it async
      await waitFor(() => {
        expect(screen.getByText("Here is some more text")).toBeInTheDocument()
      })

      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)
    }

    let documentTitle: string

    beforeEach(() => {
      documentTitle = document.title
    })

    afterEach(() => {
      document.title = documentTitle
      window.localStorage.clear()
      vi.restoreAllMocks()
    })

    it("respects the user's theme preference if set, but adds custom theme as an option", () => {
      const props = getProps()
      window.localStorage.setItem(
        LocalStore.ACTIVE_THEME,
        JSON.stringify("Light")
      )
      renderApp(props)

      sendNewSession(NEW_SESSION_JSON)

      expect(props.theme.addThemes).toHaveBeenCalled()
      // When custom theme is available, preset themes are removed
      // so user should be switched to the custom theme
      expect(props.theme.setTheme).toHaveBeenCalledWith(
        expect.objectContaining({ name: CUSTOM_THEME_NAME })
      )
    })

    it("sets the custom theme as the default if no user preference is set", () => {
      const props = getProps()
      renderApp(props)

      sendNewSession(NEW_SESSION_JSON)

      expect(props.theme.addThemes).toHaveBeenCalled()
      expect(props.theme.setTheme).toHaveBeenCalled()

      expect(props.theme.setTheme).toHaveBeenCalledWith(
        expect.objectContaining({
          name: CUSTOM_THEME_NAME,
        })
      )
    })

    it("sets the custom theme again if a custom theme is already active", () => {
      window.localStorage.setItem(
        LocalStore.ACTIVE_THEME,
        JSON.stringify("System")
      )
      const props = getProps()
      props.theme.activeTheme = {
        ...lightTheme,
        name: CUSTOM_THEME_NAME,
      }
      renderApp(props)

      sendNewSession(NEW_SESSION_JSON)

      expect(props.theme.addThemes).toHaveBeenCalled()
      // setTheme SHOULD be called to update with the full server config while preserving the selection
      expect(props.theme.setTheme).toHaveBeenCalledWith(
        expect.objectContaining({ name: CUSTOM_THEME_NAME })
      )
    })

    it("removes the custom theme from theme options if one is not received from the server", () => {
      const props = getProps()
      renderApp(props)

      // Send Forward message with custom theme
      sendNewSession(NEW_SESSION_JSON)
      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: null,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(2)

      // @ts-expect-error - addThemes is not typed as a vitest mock
      expect(props.theme.addThemes.mock.calls[1][0]).toEqual([])
    })

    it("removes custom theme when server sends null for customTheme", () => {
      const props = getProps()
      renderApp(props)

      // First, send a custom theme to establish it
      sendNewSession(NEW_SESSION_JSON)

      // @ts-expect-error - addThemes is not typed as a vitest mock
      props.theme.addThemes.mockClear()

      // Then send null to remove the custom theme
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: null,
      })

      // Should call addThemes with empty array to remove custom themes
      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)

      // @ts-expect-error - addThemes is not typed as a vitest mock
      expect(props.theme.addThemes.mock.calls[0][0]).toEqual([])
    })

    it("Does not change dark/light/auto user preferences when removing a custom theme", () => {
      const props = getProps()
      renderApp(props)

      // Send Forward message with custom theme
      sendNewSession(NEW_SESSION_JSON)
      expect(props.theme.setTheme).toHaveBeenCalled()
      // @ts-expect-error - setTheme is not typed as a vitest mock
      props.theme.setTheme.mockClear()

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: null,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(2)

      // @ts-expect-error - addThemes is not typed as a vitest mock
      expect(props.theme.addThemes.mock.calls[1][0]).toEqual([])

      expect(props.theme.setTheme).not.toHaveBeenCalled()
    })

    it("Changes theme to auto when user has a custom theme selected and it is removed", () => {
      const props = getProps()
      props.theme.activeTheme = {
        ...lightTheme,
        name: CUSTOM_THEME_NAME,
      }
      renderApp(props)

      // Send Forward message with custom theme
      sendNewSession(NEW_SESSION_JSON)

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: null,
      })
      expect(props.theme.addThemes).toHaveBeenCalledTimes(2)
      // @ts-expect-error - addThemes is not typed as a vitest mock
      expect(props.theme.addThemes.mock.calls[1][0]).toEqual([])

      expect(props.theme.setTheme).toHaveBeenCalledTimes(2)
      // @ts-expect-error - setTheme is not typed as a vitest mock
      expect(props.theme.setTheme.mock.calls[1][0]).toEqual(
        getHostSpecifiedTheme()
      )
    })

    it("updates the custom theme if the one received from server has different hash", () => {
      const props = getProps()

      renderApp(props)
      const customThemeConfig = new CustomThemeConfig({ primaryColor: "blue" })

      // Send Forward message with custom theme
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: customThemeConfig,
      })

      // Send Forward message with different custom theme
      sendNewSession(NEW_SESSION_JSON)

      expect(props.theme.addThemes).toHaveBeenCalled()
      expect(props.theme.setTheme).toHaveBeenCalled()
    })

    it("does nothing if the custom theme received from server has a matching hash", () => {
      const props = getProps()

      renderApp(props)
      const customThemeConfig = new CustomThemeConfig({ primaryColor: "blue" })

      // Send Forward message with custom theme
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: customThemeConfig,
      })
      expect(props.theme.addThemes).toHaveBeenCalled()
      expect(props.theme.setTheme).toHaveBeenCalled()

      // @ts-expect-error - addThemes is not typed as a vitest mock
      props.theme.addThemes.mockClear()
      // @ts-expect-error - setTheme is not typed as a vitest mock
      props.theme.setTheme.mockClear()

      // Send Forward message with same custom theme
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: customThemeConfig,
      })

      expect(props.theme.addThemes).not.toHaveBeenCalled()
      expect(props.theme.setTheme).not.toHaveBeenCalled()
    })

    it("processes null theme on first newSession to clear any cached custom themes", () => {
      const props = getProps()
      renderApp(props)

      // Send first newSession with null custom theme
      // This should process the theme (themeHash changes from "" to "hash_for_undefined_custom_theme")
      // and call addThemes([]) to clear any cached custom themes from localStorage
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: null,
      })

      // Should call addThemes to clear custom themes
      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
      // @ts-expect-error - addThemes is not typed as a vitest mock
      expect(props.theme.addThemes.mock.calls[0][0]).toEqual([])
    })

    it("does not update theme when receiving theme with nested objects in different key orders", () => {
      const props = getProps()
      renderApp(props)

      // Create theme config with nested objects in a specific key order
      const theme1 = new CustomThemeConfig({
        primaryColor: "blue",
        backgroundColor: "white",
        sidebar: {
          backgroundColor: "gray",
          textColor: "black",
        },
        light: {
          primaryColor: "lightblue",
          textColor: "darkgray",
        },
      })

      // Send first theme
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme1,
      })

      // Reset mocks to check subsequent calls
      vi.mocked(props.theme.addThemes).mockClear()
      vi.mocked(props.theme.setTheme).mockClear()

      // Send same theme with keys in different order (including nested objects)
      const theme2 = new CustomThemeConfig({
        sidebar: {
          textColor: "black",
          backgroundColor: "gray",
        },
        primaryColor: "blue",
        light: {
          textColor: "darkgray",
          primaryColor: "lightblue",
        },
        backgroundColor: "white",
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme2,
      })

      // Should not update theme since the content is identical
      expect(props.theme.addThemes).not.toHaveBeenCalled()
      expect(props.theme.setTheme).not.toHaveBeenCalled()
    })

    it("updates theme when receiving theme with different values", () => {
      const props = getProps()
      renderApp(props)

      const theme1 = new CustomThemeConfig({
        primaryColor: "blue",
        backgroundColor: "white",
      })

      // Send first theme
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme1,
      })

      // Reset mocks to check subsequent calls
      vi.mocked(props.theme.addThemes).mockClear()
      vi.mocked(props.theme.setTheme).mockClear()

      // Send different theme
      const theme2 = new CustomThemeConfig({
        primaryColor: "red",
        backgroundColor: "white",
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme2,
      })

      // Should update theme since the content is different
      expect(props.theme.addThemes).toHaveBeenCalled()
      expect(props.theme.setTheme).toHaveBeenCalled()
    })

    it("performs one-time initialization", () => {
      renderApp(getProps())

      // @ts-expect-error - SessionInfo is not typed as a vitest mock
      const sessionInfo = SessionInfo.mock.results[0].value

      const setCurrentSpy = vi.spyOn(sessionInfo, "setCurrent")

      act(() => {
        const fwMessage = new ForwardMsg()
        fwMessage.newSession = cloneDeep(NEW_SESSION_JSON)
        fwMessage.metadata = new ForwardMsgMetadata({
          run: cloneDeep(RUN_IDENTITY_JSON),
        })
        expect(sessionInfo.isSet).toBe(false)
        getMockConnectionManagerProp("onMessage")(fwMessage)
      })

      expect(setCurrentSpy).toHaveBeenCalledTimes(1)
      expect(sessionInfo.isSet).toBe(true)
    })

    it("performs one-time initialization only once", () => {
      renderApp(getProps())

      // @ts-expect-error - SessionInfo is not typed as a vitest mock
      const sessionInfo = SessionInfo.mock.results[0].value

      const setCurrentSpy = vi.spyOn(sessionInfo, "setCurrent")

      expect(sessionInfo.isSet).toBe(false)
      sendNewSession(NEW_SESSION_JSON)

      expect(setCurrentSpy).toHaveBeenCalledTimes(1)
      expect(sessionInfo.isSet).toBe(true)
      setCurrentSpy.mockClear()

      sendNewSession(NEW_SESSION_JSON)
      sendNewSession(NEW_SESSION_JSON)
      sendNewSession(NEW_SESSION_JSON)
      expect(setCurrentSpy).not.toHaveBeenCalled()
      expect(sessionInfo.isSet).toBe(true)
    })

    it("performs one-time initialization after a new session is received", () => {
      renderApp(getProps())

      // @ts-expect-error - SessionInfo is not typed as a vitest mock
      const sessionInfo = SessionInfo.mock.results[0].value

      const setCurrentSpy = vi.spyOn(sessionInfo, "setCurrent")

      expect(sessionInfo.isSet).toBe(false)
      sendNewSession(NEW_SESSION_JSON)

      expect(setCurrentSpy).toHaveBeenCalledTimes(1)
      expect(sessionInfo.isSet).toBe(true)
      setCurrentSpy.mockClear()

      sendNewSession(NEW_SESSION_JSON)
      expect(setCurrentSpy).not.toHaveBeenCalled()
      expect(sessionInfo.isSet).toBe(true)
      expect(sessionInfo.current.isConnected).toBe(true)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.PINGING_SERVER
        )
      })

      // the sessioninfo is set but is now marked as disconnected
      expect(sessionInfo.isSet).toBe(true)
      expect(sessionInfo.current.isConnected).toBe(false)
      // For clearing the current session info
      expect(setCurrentSpy).toHaveBeenCalledTimes(1)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      sendNewSession(NEW_SESSION_JSON)

      expect(setCurrentSpy).toHaveBeenCalledTimes(2)
      expect(sessionInfo.isSet).toBe(true)
      expect(sessionInfo.current.isConnected).toBe(true)
    })

    it("should set window.prerenderReady to true after app script is run successfully first time", () => {
      renderApp(getProps())

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTING
        )
        // @ts-expect-error - prerenderReady is missing from Window
        expect(window.prerenderReady).toBe(false)

        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })

      // @ts-expect-error - prerenderReady is missing from Window
      expect(window.prerenderReady).toBe(false)

      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: false,
      })

      // @ts-expect-error - prerenderReady is missing from Window
      expect(window.prerenderReady).toBe(true)

      // window.prerenderReady is set to true after first run
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })
      // @ts-expect-error - prerenderReady is missing from Window
      expect(window.prerenderReady).toBe(true)
    })

    it("plumbs appPages and currentPageScriptHash to the AppView component", () => {
      renderApp(getProps())
      const appPages = [
        {
          pageScriptHash: "hash1",
          pageName: "page1",
          urlPathname: "page1",
          isDefault: true,
        },
        {
          pageScriptHash: "hash2",
          pageName: "page2",
          urlPathname: "page2",
          sectionHeader: "",
        },
      ]
      sendNewSession({
        ...NEW_SESSION_JSON,
        pageScriptHash: "hash1",
      })

      sendForwardMessage("navigation", {
        appPages,
        pageScriptHash: "hash1",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      expect(screen.getByTestId("stSidebarNav")).toBeInTheDocument()
      const navLinks = screen.queryAllByTestId("stSidebarNavLink")
      expect(navLinks).toHaveLength(2)
      expect(navLinks[0]).toHaveStyle("font-weight: 600")
      expect(navLinks[1]).toHaveStyle("font-weight: 400")

      expect(document.title).toBe("page1")
      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SET_APP_PAGES",
        appPages,
      })
      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SET_CURRENT_PAGE_NAME",
        currentPageName: "",
        currentPageScriptHash: "hash1",
      })
    })

    it("clears app elements if currentPageScriptHash changes", async () => {
      await makeAppWithElements()

      sendNewSession({
        ...NEW_SESSION_JSON,
        pageScriptHash: "different_hash",
      })

      await waitFor(() =>
        expect(screen.queryByText("Here is some text")).not.toBeInTheDocument()
      )
    })

    it("does not add stale app elements if currentPageScriptHash changes", async () => {
      await makeAppWithElements()

      sendNewSession(
        {
          ...NEW_SESSION_JSON,
          pageScriptHash: "different_hash",
        },
        { scriptRunId: "different_script_run_id", fragmentIds: [] }
      )

      // elements are cleared
      expect(
        screen.queryByText("Here is some more text")
      ).not.toBeInTheDocument()

      // Run the script with one new element
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: {
              body: "Here is some other text",
              help: "",
            },
          },
        },
        { deltaPath: [0, 0] }
      )

      // Wait for the new element to appear on the screen
      await waitFor(() => {
        expect(screen.getByText("Here is some other text")).toBeInTheDocument()
      })

      // Continue to expect the original element removed
      expect(
        screen.queryByText("Here is some more text")
      ).not.toBeInTheDocument()
    })

    it("doesn't clear app elements if currentPageScriptHash doesn't change", async () => {
      await makeAppWithElements()

      sendNewSession(NEW_SESSION_JSON)

      const element = await screen.findByText("Here is some text")
      expect(element).toBeInTheDocument()
    })

    it("resets document title if not fragment", () => {
      renderApp(getProps())

      document.title = "some title"

      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "script_run_id",
        fragmentIds: [],
      })
      sendForwardMessage("navigation", {
        appPages: [
          {
            pageScriptHash: "page_script_hash",
            pageName: "streamlit app",
            urlPathname: "streamlit_app",
            isDefault: true,
          },
          {
            pageScriptHash: "hash2",
            pageName: "page2",
            urlPathname: "page2",
          },
        ],
        pageScriptHash: "page_script_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      expect(document.title).toBe("streamlit app")
    })

    it("does *not* reset document title if fragment", () => {
      renderApp(getProps())

      document.title = "some title"

      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "script_run_id",
        fragmentIds: ["myFragmentId"],
      })

      expect(document.title).toBe("some title")
    })

    it("clears transient nodes for the fragments in the run identity", () => {
      renderApp(getProps())
      sendNewSession(NEW_SESSION_JSON)

      const clearTransientNodesSpy = vi.spyOn(
        AppRoot.prototype,
        "clearTransientNodes"
      )

      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "fragment_run_id",
        fragmentIds: ["myFragmentId"],
      })

      expect(clearTransientNodesSpy).toHaveBeenCalledTimes(1)
      expect(clearTransientNodesSpy).toHaveBeenCalledWith(["myFragmentId"])
    })

    it("renders under a placeholder run when the run identity is missing", async () => {
      const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})
      renderApp(getProps())

      sendForwardMessage("newSession", NEW_SESSION_JSON)
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: { body: "Rendered without run identity", help: "" },
          },
        },
        { deltaPath: [0, 0] }
      )

      expect(logErrorSpy).toHaveBeenCalledWith(
        "Received a new_session message without run identity metadata."
      )
      expect(
        await screen.findByText("Rendered without run identity")
      ).toBeVisible()
      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-script-state",
        ScriptRunState.RUNNING
      )
    })

    it("does not log an error when the run identity is present", () => {
      const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})
      renderApp(getProps())

      sendNewSession(NEW_SESSION_JSON)

      expect(logErrorSpy).not.toHaveBeenCalled()
    })
  })

  describe("Header", () => {
    afterEach(() => {
      vi.mocked(isEmbed).mockReset()
      vi.mocked(isToolbarDisplayed).mockReset()

      vi.clearAllMocks()
    })

    it("renders with status widget, toolbar, and main menu by default", () => {
      renderApp(getProps())
      sendNewSession(NEW_SESSION_JSON)

      expect(screen.getByTestId("stHeader")).toBeVisible()
      expect(screen.getByTestId("stToolbar")).toBeVisible()
      expect(screen.getByTestId("stStatusWidget")).toBeVisible()
      expect(screen.getByTestId("stMainMenu")).toBeVisible()
    })

    it("hides the top bar if hideTopBar === true", () => {
      renderApp(getProps())
      // hideTopBar is true by default

      expect(screen.queryByTestId("stStatusWidget")).toBeNull()
      expect(screen.queryByTestId("stToolbarActions")).toBeNull()
    })

    it("shows the top bar if hideTopBar === false", () => {
      renderApp(getProps())

      sendNewSession(NEW_SESSION_JSON)

      expect(screen.getByTestId("stStatusWidget")).toBeVisible()
      expect(screen.getByTestId("stToolbarActions")).toBeVisible()
    })

    it("does not render when app embedded & showToolbar is false", () => {
      // Mock returns of util functions
      vi.mocked(isEmbed).mockReturnValue(true)
      vi.mocked(isToolbarDisplayed).mockReturnValue(false)

      renderApp(getProps())
      sendNewSession(NEW_SESSION_JSON)

      // main menu should not render
      expect(screen.queryByTestId("stMainMenu")).toBeNull()
    })

    it("renders when app embedded & showToolbar is true", () => {
      // Mock returns of util functions
      vi.mocked(isEmbed).mockReturnValue(true)
      vi.mocked(isToolbarDisplayed).mockReturnValue(true)

      renderApp(getProps())
      sendNewSession(NEW_SESSION_JSON)

      // Header/main menu should render
      expect(screen.getByTestId("stHeader")).toBeVisible()
      expect(screen.getByTestId("stMainMenu")).toBeVisible()
    })
  })

  describe("DeployButton", () => {
    let prevWindowLocation: Location

    beforeEach(() => {
      prevWindowLocation = window.location
    })

    afterEach(() => {
      Object.defineProperty(window, "location", {
        value: prevWindowLocation,
        writable: true,
        configurable: true,
      })
    })

    it("initially button should be hidden", () => {
      renderApp(getProps())

      expect(screen.queryByTestId("stAppDeployButton")).not.toBeInTheDocument()
    })

    it("button should be visible in development mode", () => {
      renderApp(getProps())

      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.DEVELOPER,
        },
      })

      expect(screen.getByTestId("stAppDeployButton")).toBeInTheDocument()
    })

    it("button should be hidden in viewer mode", () => {
      renderApp(getProps())

      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.VIEWER,
        },
      })

      expect(screen.queryByTestId("stAppDeployButton")).not.toBeInTheDocument()
    })

    it("button should be hidden for hello app", () => {
      renderApp(getProps())

      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.VIEWER,
        },
        initialize: {
          ...NEW_SESSION_JSON.initialize,
          isHello: true,
        },
      })

      expect(screen.queryByTestId("stAppDeployButton")).not.toBeInTheDocument()
    })

    it("button should be hidden when script changes on disk", async () => {
      renderApp(getProps())

      // First make the button visible by setting developer mode
      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.DEVELOPER,
        },
      })

      expect(screen.getByTestId("stAppDeployButton")).toBeInTheDocument()

      // Send scriptChangedOnDisk event
      sendForwardMessage("sessionEvent", {
        type: "scriptChangedOnDisk",
      })

      await waitFor(() => {
        expect(
          screen.queryByTestId("stAppDeployButton")
        ).not.toBeInTheDocument()
      })
    })

    it("button should reappear when script starts running after file change", () => {
      renderApp(getProps())

      // First make the button visible by setting developer mode
      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.DEVELOPER,
        },
      })

      expect(screen.getByTestId("stAppDeployButton")).toBeInTheDocument()

      // Send scriptChangedOnDisk event
      sendForwardMessage("sessionEvent", {
        type: "scriptChangedOnDisk",
      })

      expect(screen.queryByTestId("stAppDeployButton")).not.toBeInTheDocument()

      // Send session status changed with script running
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })

      expect(screen.getByTestId("stAppDeployButton")).toBeInTheDocument()
    })

    it("button should be hidden for non-localhost hostname", () => {
      mockWindowLocation("myapp.streamlit.app")

      renderApp(getProps())

      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.DEVELOPER,
        },
      })

      // Deploy button should not appear even in DEVELOPER mode when not on localhost
      expect(screen.queryByTestId("stAppDeployButton")).not.toBeInTheDocument()
    })

    describe("deploy flow", () => {
      const sendDeveloperSession = (): void => {
        sendNewSession({
          ...NEW_SESSION_JSON,
          config: {
            ...NEW_SESSION_JSON.config,
            toolbarMode: Config.ToolbarMode.DEVELOPER,
          },
        })
      }

      it("requests git info and opens the deploy dialog when clicked", async () => {
        const user = userEvent.setup()
        renderApp(getProps())
        sendDeveloperSession()
        const connectionManager = getMockConnectionManager(true)
        const metricsMgr = getStoredValue<MetricsManager>(MetricsManager)

        expect(
          screen.queryByText("Streamlit Community Cloud")
        ).not.toBeInTheDocument()

        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mockClear()
        await user.click(screen.getByRole("button", { name: "Deploy" }))

        expect(metricsMgr.enqueue).toHaveBeenCalledWith("menuClick", {
          label: "deployButtonInApp",
        })
        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
        expect(
          // @ts-expect-error - sendMessage is not typed as a vitest mock
          connectionManager.sendMessage.mock.calls[0][0].toJSON()
        ).toStrictEqual({ loadGitInfo: true })
        expect(screen.getByText("Streamlit Community Cloud")).toBeVisible()
      })

      it("shows a deploy error for a detached HEAD and re-requests git info on Try again", async () => {
        const user = userEvent.setup()
        renderApp(getProps())
        sendDeveloperSession()
        const connectionManager = getMockConnectionManager(true)

        sendForwardMessage("gitInfoChanged", {
          repository: "streamlit/app",
          branch: "main",
          module: "streamlit_app.py",
          untrackedFiles: [],
          uncommittedFiles: [],
          state: GitInfo.GitStates.HEAD_DETACHED,
        })

        await user.click(screen.getByRole("button", { name: "Deploy" }))
        await user.click(screen.getByRole("button", { name: "Deploy now" }))

        expect(screen.getByText("Unable to deploy")).toBeVisible()
        expect(
          screen.getByText("This Git tree is in a detached HEAD state.")
        ).toBeVisible()
        // The error dialog replaces the deploy dialog.
        expect(
          screen.queryByText("Streamlit Community Cloud")
        ).not.toBeInTheDocument()

        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mockClear()
        await user.click(screen.getByRole("button", { name: "Try again" }))

        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
        expect(
          // @ts-expect-error - sendMessage is not typed as a vitest mock
          connectionManager.sendMessage.mock.calls[0][0].toJSON()
        ).toStrictEqual({ loadGitInfo: true })
      })

      it("does not request git info when disconnected", async () => {
        const user = userEvent.setup()
        const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})
        try {
          renderApp(getProps())
          sendDeveloperSession()
          const connectionManager = getMockConnectionManager(false)

          await user.click(screen.getByRole("button", { name: "Deploy" }))

          expect(connectionManager.sendMessage).not.toHaveBeenCalled()
          expect(logErrorSpy).toHaveBeenCalledWith(
            "Cannot load git information when disconnected from server."
          )
          // The dialog still opens so the user can read the deploy options.
          expect(screen.getByText("Streamlit Community Cloud")).toBeVisible()
        } finally {
          logErrorSpy.mockRestore()
        }
      })
    })
  })

  describe("App.onHistoryChange", () => {
    const CURRENT_NEW_SESSION_JSON = {
      config: {
        gatherUsageStats: false,
        maxCachedMessageAge: 0,
        allowRunOnSave: false,
        hideSidebarNav: false,
      },
      customTheme: {
        primaryColor: "red",
        fontFaces: [],
      },
      initialize: {
        userInfo: {
          installationId: "installationId",
          installationIdV3: "installationIdV3",
          installationIdV4: "mockInstallationIdV4",
        },
        environmentInfo: {
          streamlitVersion: "streamlitVersion",
          pythonVersion: "pythonVersion",
        },
        sessionStatus: {
          runOnSave: false,
          scriptIsRunning: false,
        },
        sessionId: "sessionId",
        isHello: false,
      },
      appPages: [],
      pageScriptHash: "top_hash",
    }
    const THIS_NAVIGATION_JSON = {
      appPages: [
        {
          pageScriptHash: "top_hash",
          pageName: "streamlit app",
          urlPathname: "",
          isDefault: true,
        },
        {
          pageScriptHash: "sub_hash",
          pageName: "page2",
          urlPathname: "page2",
        },
      ],
      pageScriptHash: "top_hash",
      fragmentIdsThisRun: [],
      sections: [],
      position: Navigation.Position.SIDEBAR,
    }

    beforeEach(() => {
      window.history.pushState({}, "", "/")
    })

    it("handles popState events, e.g. clicking browser's back button", async () => {
      renderApp(getProps())

      sendNewSession({
        ...CURRENT_NEW_SESSION_JSON,
        pageScriptHash: "sub_hash",
      })
      sendForwardMessage("navigation", {
        ...THIS_NAVIGATION_JSON,
        pageScriptHash: "sub_hash",
      })

      sendNewSession({
        ...CURRENT_NEW_SESSION_JSON,
        pageScriptHash: "top_hash",
      })
      sendForwardMessage("navigation", {
        ...THIS_NAVIGATION_JSON,
        pageScriptHash: "top_hash",
      })

      sendNewSession({
        ...CURRENT_NEW_SESSION_JSON,
        pageScriptHash: "sub_hash",
      })
      sendForwardMessage("navigation", {
        ...THIS_NAVIGATION_JSON,
        pageScriptHash: "sub_hash",
      })

      const connectionManager = getMockConnectionManager()

      window.history.back()
      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      })

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript
          .pageScriptHash
      ).toBe("top_hash")
      // @ts-expect-error - sendMessage is not typed as a vitest mock
      connectionManager.sendMessage.mockClear()

      window.history.back()
      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      })

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript
          .pageScriptHash
      ).toBe("sub_hash")
    })

    it("doesn't rerun when we are on the same page and the url contains an anchor", () => {
      renderApp(getProps())

      window.history.pushState({}, "", "#foo_bar")
      const connectionManager = getMockConnectionManager()

      expect(connectionManager.sendMessage).not.toHaveBeenCalled()
      window.history.back()
      expect(connectionManager.sendMessage).not.toHaveBeenCalled()
    })

    it("does rerun when we are navigating to a different page and the last window history url contains an anchor", async () => {
      renderApp(getProps())

      // navigate to current page with anchor
      window.history.pushState({}, "", "#foo_bar")
      window.history.back()
      const connectionManager = getMockConnectionManager()
      expect(connectionManager.sendMessage).not.toHaveBeenCalled()

      sendNewSession({
        ...CURRENT_NEW_SESSION_JSON,
        pageScriptHash: "sub_hash",
      })
      sendForwardMessage("navigation", {
        ...THIS_NAVIGATION_JSON,
        pageScriptHash: "sub_hash",
      })
      window.history.back()

      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      })

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript
          .pageScriptHash
      ).toBe("top_hash")
    })

    it("preserves query params from URL on first script run after browser back button", async () => {
      renderApp(getProps())

      sendNewSession({
        ...CURRENT_NEW_SESSION_JSON,
        pageScriptHash: "top_hash",
      })
      sendForwardMessage("navigation", {
        ...THIS_NAVIGATION_JSON,
        pageScriptHash: "top_hash",
      })

      const connectionManager = getMockConnectionManager()
      // @ts-expect-error - sendMessage is not typed as a vitest mock
      connectionManager.sendMessage.mockClear()

      // Navigate to page2
      sendNewSession({
        ...CURRENT_NEW_SESSION_JSON,
        pageScriptHash: "sub_hash",
      })
      sendForwardMessage("navigation", {
        ...THIS_NAVIGATION_JSON,
        pageScriptHash: "sub_hash",
      })

      // @ts-expect-error - sendMessage is not typed as a vitest mock
      connectionManager.sendMessage.mockClear()

      // Simulate user clicking browser back button to main page with query params.
      // In a real browser, the URL would be restored to include query params.
      // In JSDOM, we need to manually set the URL before triggering popstate.
      window.history.pushState({}, "", "/?mykey=myvalue")
      act(() => {
        window.dispatchEvent(new PopStateEvent("popstate"))
      })

      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      })

      // Verify the query params from the URL are preserved in the rerun message
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.queryString
      ).toBe("mykey=myvalue")
    })

    it("uses current URL query params when browser history stays on the same page", async () => {
      renderApp(getProps())

      sendNewSession({
        ...CURRENT_NEW_SESSION_JSON,
        pageScriptHash: "top_hash",
      })
      sendForwardMessage("navigation", {
        ...THIS_NAVIGATION_JSON,
        pageScriptHash: "top_hash",
      })

      // Simulate stale query params stored from an earlier server update.
      sendForwardMessage("pageInfoChanged", {
        queryString: "stale=oldvalue",
      })

      const connectionManager = getMockConnectionManager()
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      // @ts-expect-error - sendMessage is not typed as a vitest mock
      connectionManager.sendMessage.mockClear()
      // @ts-expect-error - sendMessageToHost is not typed as a vitest mock
      hostCommunicationMgr.sendMessageToHost.mockClear()

      // Simulate browser back/forward changing URL query params on same page.
      window.history.pushState({}, "", "/?fresh=newvalue")
      act(() => {
        window.dispatchEvent(new PopStateEvent("popstate"))
      })

      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      })

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SET_QUERY_PARAM",
        queryParams: "?fresh=newvalue",
      })
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.queryString
      ).toBe("fresh=newvalue")
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript
          .pageScriptHash
      ).toBe("top_hash")
    })

    it("uses current URL query params when same-page popstate URL has a fragment", async () => {
      renderApp(getProps())

      sendNewSession({
        ...CURRENT_NEW_SESSION_JSON,
        pageScriptHash: "top_hash",
      })
      sendForwardMessage("navigation", {
        ...THIS_NAVIGATION_JSON,
        pageScriptHash: "top_hash",
      })

      sendForwardMessage("pageInfoChanged", {
        queryString: "stale=oldvalue",
      })

      const connectionManager = getMockConnectionManager()
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      // @ts-expect-error - sendMessage is not typed as a vitest mock
      connectionManager.sendMessage.mockClear()
      // @ts-expect-error - sendMessageToHost is not typed as a vitest mock
      hostCommunicationMgr.sendMessageToHost.mockClear()

      window.history.pushState({}, "", "/?fresh=newvalue#section")
      act(() => {
        window.dispatchEvent(new PopStateEvent("popstate"))
      })

      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      })

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SET_QUERY_PARAM",
        queryParams: "?fresh=newvalue",
      })
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.queryString
      ).toBe("fresh=newvalue")
    })

    it("reruns same-page history before navigation metadata arrives", async () => {
      renderApp(getProps())

      sendNewSession({
        ...CURRENT_NEW_SESSION_JSON,
        pageScriptHash: "spa_hash",
      })

      const connectionManager = getMockConnectionManager()
      // @ts-expect-error - sendMessage is not typed as a vitest mock
      connectionManager.sendMessage.mockClear()

      window.history.pushState({}, "", "/?mock_element_id=mock-element-03")
      act(() => {
        window.dispatchEvent(new PopStateEvent("popstate"))
      })

      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      })

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.queryString
      ).toBe("mock_element_id=mock-element-03")
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript
          .pageScriptHash
      ).toBe("spa_hash")
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript
          .isHistoryNavigation
      ).toBe(true)
    })

    const navigateHistory = (url: string): void => {
      window.history.pushState({}, "", url)
      act(() => {
        window.dispatchEvent(new PopStateEvent("popstate"))
      })
    }

    it("ignores history navigation before the first session", () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager()

      navigateHistory("/?param=1")
      expect(connectionManager.sendMessage).not.toHaveBeenCalled()

      // The same navigation reruns the app once a page is known.
      sendNewSession(CURRENT_NEW_SESSION_JSON)
      navigateHistory("/?param=1")
      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
    })

    it("does not rerun an active page for anchor-only history navigation", () => {
      renderApp(getProps())
      sendNewSession(CURRENT_NEW_SESSION_JSON)
      sendForwardMessage("navigation", THIS_NAVIGATION_JSON)
      const connectionManager = getMockConnectionManager()

      navigateHistory("/#section")
      expect(connectionManager.sendMessage).not.toHaveBeenCalled()

      // An anchor does not suppress the rerun when the query string changes.
      navigateHistory("/?param=1#section")
      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
    })

    it("does not set isHistoryNavigation on ordinary widget reruns", async () => {
      renderApp(getProps())

      sendNewSession({
        ...CURRENT_NEW_SESSION_JSON,
        pageScriptHash: "spa_hash",
      })

      const connectionManager = getMockConnectionManager()
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      // @ts-expect-error - sendMessage is not typed as a vitest mock
      connectionManager.sendMessage.mockClear()

      widgetStateManager.sendUpdateWidgetsMessage(undefined)

      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      })

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript
          .isHistoryNavigation
      ).toBeFalsy()
    })
  })

  describe("App.handlePageConfigChanged", () => {
    let documentTitle: string

    beforeEach(() => {
      documentTitle = document.title
    })

    afterEach(() => {
      document.title = documentTitle
    })

    it("sets document title when 'PageConfig.title' is set", () => {
      renderApp(getProps())
      sendForwardMessage("pageConfigChanged", {
        title: "Jabberwocky",
      })

      expect(document.title).toBe("Jabberwocky")
    })

    it("sends the page favicon to the host when 'PageConfig.favicon' is set", () => {
      renderApp(getProps())
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      sendForwardMessage("pageConfigChanged", {
        favicon: ":material/home:",
      })

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SET_PAGE_FAVICON",
        favicon:
          "https://fonts.gstatic.com/s/i/short-term/release/materialsymbolsrounded/home/default/24px.svg",
      })
    })

    it.each([
      { initialSidebarWidth: { pixelWidth: 400 }, expectedWidth: "400px" },
      { initialSidebarWidth: undefined, expectedWidth: "300px" },
    ])(
      "opens the sidebar at $expectedWidth for initialSidebarWidth=$initialSidebarWidth",
      ({ initialSidebarWidth, expectedWidth }) => {
        window.localStorage.removeItem("sidebarWidth")
        renderApp(getProps())
        sendNewSession(NEW_SESSION_JSON)
        sendForwardMessage("pageConfigChanged", { initialSidebarWidth })
        sendForwardMessage(
          "delta",
          {
            type: "newElement",
            newElement: { type: "text", text: { body: "in sidebar" } },
          },
          { deltaPath: [1, 0] }
        )

        expect(screen.getByTestId("stSidebar")).toHaveStyle({
          width: expectedWidth,
        })
      }
    )

    it("shows the About dialog from the menu and hides About once cleared", async () => {
      const user = userEvent.setup()
      renderApp(getProps())
      sendNewSession(NEW_SESSION_JSON)

      sendForwardMessage("pageConfigChanged", {
        menuItems: { aboutSectionMd: "Custom about text" },
      })

      await openMenu()
      await user.click(screen.getByRole("menuitem", { name: "About" }))

      expect(screen.getByText("Custom about text")).toBeVisible()

      await user.click(screen.getByRole("button", { name: /close/i }))
      expect(screen.queryByText("Custom about text")).not.toBeInTheDocument()

      sendForwardMessage("pageConfigChanged", {
        menuItems: { clearAboutMd: true },
      })

      await openMenu()
      expect(
        screen.queryByRole("menuitem", { name: "About" })
      ).not.toBeInTheDocument()
    })
  })

  // Using this to test the functionality provided through st.query_params.
  // Please see https://github.com/streamlit/streamlit/issues/2887 for more context on this.
  describe("App.handlePageInfoChanged", () => {
    let pushStateSpy: MockInstance
    let replaceStateSpy: MockInstance

    beforeEach(() => {
      window.history.pushState({}, "", "/")

      pushStateSpy = vi.spyOn(window.history, "pushState")
      replaceStateSpy = vi.spyOn(window.history, "replaceState")
    })

    afterEach(() => {
      pushStateSpy.mockRestore()
      replaceStateSpy.mockRestore()
      // Reset the value of document.location.pathname.
      window.history.pushState({}, "", "/")
    })

    it("does not override the pathname when setting query params", () => {
      renderApp(getProps())
      const pathname = "/foo/bar/"
      // Set the value of document.location.pathname to pathname.
      window.history.pushState({}, "", pathname)

      const queryString = "flying=spaghetti&monster=omg"
      const expectedUrl = `${pathname}?${queryString}`

      sendForwardMessage("pageInfoChanged", {
        queryString,
      })

      expect(pushStateSpy).toHaveBeenLastCalledWith({}, "", expectedUrl)
    })

    it("does not override the pathname when resetting query params", () => {
      renderApp(getProps())
      const pathname = "/foo/bar/"
      // Seed a query string so that resetting it is an actual URL change.
      window.history.pushState({}, "", `${pathname}?flying=spaghetti`)
      pushStateSpy.mockClear()

      sendForwardMessage("pageInfoChanged", {
        queryString: "",
      })

      expect(pushStateSpy).toHaveBeenLastCalledWith({}, "", pathname)
    })

    it("resets query params as expected when at the root pathname", () => {
      renderApp(getProps())
      // Seed a query string so that resetting it is an actual URL change.
      window.history.pushState({}, "", "/?flying=spaghetti")
      pushStateSpy.mockClear()

      sendForwardMessage("pageInfoChanged", {
        queryString: "",
      })

      expect(pushStateSpy).toHaveBeenLastCalledWith({}, "", "/")
    })

    it("sets query params as expected when at the root pathname", () => {
      renderApp(getProps())
      // Note: One would typically set the value of document.location.pathname to '/' here,
      // However, this is already taking place in beforeEach().

      const queryString = "flying=spaghetti&monster=omg"

      sendForwardMessage("pageInfoChanged", {
        queryString,
      })

      const expectedUrl = `/?${queryString}`
      expect(pushStateSpy).toHaveBeenLastCalledWith({}, "", expectedUrl)
    })

    it("does not push history when the query string is unchanged", () => {
      renderApp(getProps())
      const queryString = "flying=spaghetti&monster=omg"
      window.history.pushState({}, "", `/?${queryString}`)
      pushStateSpy.mockClear()

      sendForwardMessage("pageInfoChanged", {
        queryString,
      })

      expect(pushStateSpy).not.toHaveBeenCalled()
    })

    it("does not push history when resetting already-empty query params", () => {
      renderApp(getProps())
      pushStateSpy.mockClear()

      sendForwardMessage("pageInfoChanged", {
        queryString: "",
      })

      expect(pushStateSpy).not.toHaveBeenCalled()
    })

    it("still sends SET_QUERY_PARAM to the host when the query string is unchanged", () => {
      renderApp(getProps())
      const queryString = "flying=spaghetti&monster=omg"
      window.history.pushState({}, "", `/?${queryString}`)

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      ;(hostCommunicationMgr.sendMessageToHost as Mock).mockClear()

      sendForwardMessage("pageInfoChanged", {
        queryString,
      })

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SET_QUERY_PARAM",
        queryParams: `?${queryString}`,
      })
    })

    it("uses replaceState during a pending history rerun and pushState afterwards", async () => {
      renderApp(getProps())

      sendNewSession({
        ...NEW_SESSION_JSON,
        pageScriptHash: "spa_hash",
      })

      window.history.pushState({}, "", "/?flying=spaghetti")
      act(() => {
        window.dispatchEvent(new PopStateEvent("popstate"))
      })

      const connectionManager = getMockConnectionManager()
      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalled()
      })

      pushStateSpy.mockClear()
      replaceStateSpy.mockClear()

      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN
      )

      sendForwardMessage("pageInfoChanged", {
        queryString: "",
      })

      expect(replaceStateSpy).toHaveBeenLastCalledWith({}, "", "/")
      expect(pushStateSpy).not.toHaveBeenCalled()

      sendForwardMessage("pageInfoChanged", {
        queryString: "second=1",
      })

      expect(replaceStateSpy).toHaveBeenLastCalledWith({}, "", "/?second=1")
      expect(pushStateSpy).not.toHaveBeenCalled()

      sendNewSession({
        ...NEW_SESSION_JSON,
        pageScriptHash: "spa_hash",
      })

      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      pushStateSpy.mockClear()
      replaceStateSpy.mockClear()

      sendForwardMessage("pageInfoChanged", {
        queryString: "after=1",
      })

      expect(pushStateSpy).toHaveBeenLastCalledWith({}, "", "/?after=1")
      expect(replaceStateSpy).not.toHaveBeenCalled()
    })

    it("keeps replaceState for history PageInfo after a superseding widget rerun", async () => {
      renderApp(getProps())

      sendNewSession({
        ...NEW_SESSION_JSON,
        pageScriptHash: "spa_hash",
      })

      window.history.pushState({}, "", "/?flying=spaghetti")
      act(() => {
        window.dispatchEvent(new PopStateEvent("popstate"))
      })

      const connectionManager = getMockConnectionManager()
      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalled()
      })

      // @ts-expect-error - sendMessage is not typed as a vitest mock
      connectionManager.sendMessage.mockClear()
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      widgetStateManager.sendUpdateWidgetsMessage(undefined)

      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      })

      pushStateSpy.mockClear()
      replaceStateSpy.mockClear()

      // PageInfo from the still-in-flight history run (before the widget
      // run's NewSession) must not pushState.
      sendForwardMessage("pageInfoChanged", {
        queryString: "from-history=1",
      })

      expect(replaceStateSpy).toHaveBeenLastCalledWith(
        {},
        "",
        "/?from-history=1"
      )
      expect(pushStateSpy).not.toHaveBeenCalled()

      // The superseding run's NewSession ends history replaceState so its
      // own PageInfo can pushState instead of overwriting the restored entry.
      sendNewSession({
        ...NEW_SESSION_JSON,
        pageScriptHash: "spa_hash",
      })

      pushStateSpy.mockClear()
      replaceStateSpy.mockClear()

      sendForwardMessage("pageInfoChanged", {
        queryString: "from-widget=1",
      })

      expect(pushStateSpy).toHaveBeenLastCalledWith({}, "", "/?from-widget=1")
      expect(replaceStateSpy).not.toHaveBeenCalled()
    })

    it("keeps replaceState across consecutive history NewSessions", async () => {
      renderApp(getProps())

      sendNewSession({
        ...NEW_SESSION_JSON,
        pageScriptHash: "spa_hash",
      })

      window.history.pushState({}, "", "/?first=1")
      act(() => {
        window.dispatchEvent(new PopStateEvent("popstate"))
      })

      const connectionManager = getMockConnectionManager()
      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalled()
      })

      // @ts-expect-error - sendMessage is not typed as a vitest mock
      connectionManager.sendMessage.mockClear()

      window.history.pushState({}, "", "/?second=1")
      act(() => {
        window.dispatchEvent(new PopStateEvent("popstate"))
      })

      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalled()
      })

      pushStateSpy.mockClear()
      replaceStateSpy.mockClear()

      // First history NewSession must not end replaceState for the second
      // history run that was already requested.
      sendNewSession({
        ...NEW_SESSION_JSON,
        pageScriptHash: "spa_hash",
      })

      // An interrupt finish from the first run must not drop the epoch for
      // the still-current second history request.
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN
      )

      sendForwardMessage("pageInfoChanged", {
        queryString: "after-first-ns=1",
      })

      expect(replaceStateSpy).toHaveBeenLastCalledWith(
        {},
        "",
        "/?after-first-ns=1"
      )
      expect(pushStateSpy).not.toHaveBeenCalled()

      sendNewSession({
        ...NEW_SESSION_JSON,
        pageScriptHash: "spa_hash",
      })
      sendForwardMessage("pageInfoChanged", {
        queryString: "after-second-ns=1",
      })

      expect(replaceStateSpy).toHaveBeenLastCalledWith(
        {},
        "",
        "/?after-second-ns=1"
      )
      expect(pushStateSpy).not.toHaveBeenCalled()

      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      pushStateSpy.mockClear()
      replaceStateSpy.mockClear()

      sendForwardMessage("pageInfoChanged", {
        queryString: "after-success=1",
      })

      expect(pushStateSpy).toHaveBeenLastCalledWith(
        {},
        "",
        "/?after-success=1"
      )
      expect(replaceStateSpy).not.toHaveBeenCalled()
    })

    it("keeps replaceState across an auto-rerun after history navigation", async () => {
      vi.useFakeTimers()
      try {
        renderApp(getProps())

        sendNewSession({
          ...NEW_SESSION_JSON,
          pageScriptHash: "spa_hash",
        })

        window.history.pushState({}, "", "/?flying=spaghetti")
        act(() => {
          window.dispatchEvent(new PopStateEvent("popstate"))
        })

        const connectionManager = getMockConnectionManager()
        await waitFor(() => {
          expect(connectionManager.sendMessage).toHaveBeenCalled()
        })

        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mockClear()

        // A run_every flush after the history BackMsg must not end replaceState.
        sendForwardMessage("autoRerun", {
          interval: 1.0,
          fragmentId: "frag",
        })
        act(() => {
          vi.advanceTimersByTime(1000)
        })

        await waitFor(() => {
          expect(connectionManager.sendMessage).toHaveBeenCalled()
        })

        sendNewSession({
          ...NEW_SESSION_JSON,
          pageScriptHash: "spa_hash",
        })

        pushStateSpy.mockClear()
        replaceStateSpy.mockClear()

        sendForwardMessage("pageInfoChanged", {
          queryString: "after-auto=1",
        })

        expect(replaceStateSpy).toHaveBeenLastCalledWith(
          {},
          "",
          "/?after-auto=1"
        )
        expect(pushStateSpy).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    })

    it("does not re-stick replaceState for auto-rerun after a widget supersedes history", async () => {
      vi.useFakeTimers()
      try {
        renderApp(getProps())

        sendNewSession({
          ...NEW_SESSION_JSON,
          pageScriptHash: "spa_hash",
        })

        window.history.pushState({}, "", "/?flying=spaghetti")
        act(() => {
          window.dispatchEvent(new PopStateEvent("popstate"))
        })

        const connectionManager = getMockConnectionManager()
        await waitFor(() => {
          expect(connectionManager.sendMessage).toHaveBeenCalled()
        })

        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mockClear()
        const widgetStateManager =
          getStoredValue<WidgetStateManager>(WidgetStateManager)
        widgetStateManager.sendUpdateWidgetsMessage(undefined)

        await waitFor(() => {
          expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
        })

        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mockClear()

        sendForwardMessage("autoRerun", {
          interval: 1.0,
          fragmentId: "frag",
        })
        act(() => {
          vi.advanceTimersByTime(1000)
        })

        await waitFor(() => {
          expect(connectionManager.sendMessage).toHaveBeenCalled()
        })

        sendNewSession({
          ...NEW_SESSION_JSON,
          pageScriptHash: "spa_hash",
        })

        pushStateSpy.mockClear()
        replaceStateSpy.mockClear()

        sendForwardMessage("pageInfoChanged", {
          queryString: "from-widget-auto=1",
        })

        expect(pushStateSpy).toHaveBeenLastCalledWith(
          {},
          "",
          "/?from-widget-auto=1"
        )
        expect(replaceStateSpy).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    })

    it("does not re-stick replaceState for auto-rerun after history NewSession", async () => {
      vi.useFakeTimers()
      try {
        renderApp(getProps())

        sendNewSession({
          ...NEW_SESSION_JSON,
          pageScriptHash: "spa_hash",
        })

        window.history.pushState({}, "", "/?flying=spaghetti")
        act(() => {
          window.dispatchEvent(new PopStateEvent("popstate"))
        })

        const connectionManager = getMockConnectionManager()
        await waitFor(() => {
          expect(connectionManager.sendMessage).toHaveBeenCalled()
        })

        // History run has started — a later auto-rerun is a separate interrupt,
        // not a pending coalesce.
        sendNewSession({
          ...NEW_SESSION_JSON,
          pageScriptHash: "spa_hash",
        })

        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mockClear()

        sendForwardMessage("autoRerun", {
          interval: 1.0,
          fragmentId: "frag",
        })
        act(() => {
          vi.advanceTimersByTime(1000)
        })

        await waitFor(() => {
          expect(connectionManager.sendMessage).toHaveBeenCalled()
        })

        sendNewSession({
          ...NEW_SESSION_JSON,
          pageScriptHash: "spa_hash",
        })

        pushStateSpy.mockClear()
        replaceStateSpy.mockClear()

        sendForwardMessage("pageInfoChanged", {
          queryString: "from-separate-auto=1",
        })

        expect(pushStateSpy).toHaveBeenLastCalledWith(
          {},
          "",
          "/?from-separate-auto=1"
        )
        expect(replaceStateSpy).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    })
  })

  describe("App.sendRerunBackMsg", () => {
    afterEach(() => {
      window.history.pushState({}, "", "/")
      globalThis.__mockStreamlitConfig = {}
    })

    it("sends the currentPageScriptHash if no pageScriptHash is given", () => {
      renderApp(getProps())

      // Set initial pageScriptHash
      sendNewSession({
        ...NEW_SESSION_JSON,
        pageScriptHash: "some_other_page_hash",
      })
      sendForwardMessage("navigation", {
        appPages: [
          {
            pageScriptHash: "top_hash",
            pageName: "streamlit app",
            urlPathname: "",
            isDefault: true,
          },
          {
            pageScriptHash: "some_other_page_hash",
            pageName: "page2",
            urlPathname: "page2",
          },
        ],
        pageScriptHash: "some_other_page_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      const connectionManager = getMockConnectionManager()

      widgetStateManager.sendUpdateWidgetsMessage(undefined)
      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript
          .pageScriptHash
      ).toBe("some_other_page_hash")
    })

    it("reports a dark color scheme when the active theme has a dark background", () => {
      const props = getProps()
      renderApp({
        ...props,
        theme: { ...props.theme, activeTheme: darkTheme },
      })

      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      const connectionManager = getMockConnectionManager()

      widgetStateManager.sendUpdateWidgetsMessage(undefined)

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.contextInfo
          .colorScheme
      ).toBe("dark")
    })

    it("sends the query string a bound widget wrote before React applies it", () => {
      window.history.pushState({}, "", "/?q=42")
      renderApp(getProps())

      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      const connectionManager = getMockConnectionManager()
      widgetStateManager.registerQueryParamBinding(
        "slider",
        "q",
        "double_array_value",
        [10],
        false,
        "repeated"
      )

      // act() applies the state update from the URL write only when its
      // callback returns, so the rerun sent inside it sees the update still
      // pending, as when the rerun timer runs first (WebKit).
      act(() => {
        widgetStateManager.setDoubleArrayValue("slider", [43], {
          formId: undefined,
          fragmentId: undefined,
          fromUser: true,
          triggerRerun: false,
        })
        widgetStateManager.sendUpdateWidgetsMessage(undefined)
      })

      expect(window.location.search).toBe("?q=43")
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.queryString
      ).toBe("q=43")
    })

    it("does not send a rerun when the websocket has no base URI", () => {
      const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})
      try {
        renderApp(getProps())

        const widgetStateManager =
          getStoredValue<WidgetStateManager>(WidgetStateManager)
        const connectionManager = getMockConnectionManager()
        connectionManager.getBaseUriParts = vi.fn().mockReturnValue(undefined)

        widgetStateManager.sendUpdateWidgetsMessage(undefined)

        expect(connectionManager.sendMessage).not.toHaveBeenCalled()
        expect(logErrorSpy).toHaveBeenCalledWith(
          "Cannot send rerun backMessage when disconnected from server."
        )
      } finally {
        logErrorSpy.mockRestore()
      }
    })

    it("sends cached message hashes and an increasing request ID with every rerun", () => {
      renderApp(getProps())

      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      const connectionManager = getMockConnectionManager()

      connectionManager.advertiseMessageHashes = vi
        .fn()
        .mockReturnValue(["hash1", "hash2"])

      widgetStateManager.sendUpdateWidgetsMessage(undefined)
      widgetStateManager.sendUpdateWidgetsMessage(undefined)

      const requests = vi
        .mocked(connectionManager.sendMessage)
        .mock.calls.map(([msg]) => msg.rerunScript)
      expect(requests[0]?.cachedMessageHashes).toEqual(["hash1", "hash2"])
      expect(requests.map(request => request?.rerunRequestId)).toEqual([1, 2])
      // The hashes are recorded under the ID that the request carries.
      expect(
        vi.mocked(connectionManager.advertiseMessageHashes).mock.calls
      ).toEqual([[1], [2]])
    })

    it("sets fragmentId in BackMsg", () => {
      renderApp(getProps())

      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      const connectionManager = getMockConnectionManager()

      widgetStateManager.sendUpdateWidgetsMessage(undefined)
      widgetStateManager.sendUpdateWidgetsMessage("myFragmentId")
      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(2)

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.fragmentId
      ).toBe(undefined)
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[1][0].rerunScript.fragmentId
      ).toBe("myFragmentId")
    })

    it("extracts the pageName as an empty string if we can't get a pageScriptHash (main page)", () => {
      renderApp(getProps())
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      const connectionManager = getMockConnectionManager()

      widgetStateManager.sendUpdateWidgetsMessage(undefined)
      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript
          .pageScriptHash
      ).toBe("")
    })

    it("extracts the pageName as the URL path if we can't get a pageScriptHash (non-main page)", () => {
      renderApp(getProps())
      window.history.pushState({}, "", "/foo/")
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      const connectionManager = getMockConnectionManager()

      widgetStateManager.sendUpdateWidgetsMessage(undefined)
      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.pageName
      ).toBe("foo")
    })

    it("extracts the pageName as the last part of the URL if we can't get a pageScriptHash and we have a nonempty basePath", () => {
      renderApp(getProps())
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      const connectionManager = getMockConnectionManager()

      vi.spyOn(connectionManager, "getBaseUriParts").mockReturnValue({
        pathname: "/foo/bar",
        hostname: "",
        port: "8501",
      } as URL)

      window.history.pushState({}, "", "/foo/bar/baz")
      widgetStateManager.sendUpdateWidgetsMessage(undefined)

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.pageName
      ).toBe("baz")
    })

    it("extracts pageName if StreamlitConfig.MAIN_PAGE_BASE_URL is set (main page)", () => {
      renderApp(getProps())
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      const connectionManager = getMockConnectionManager()

      globalThis.__mockStreamlitConfig.MAIN_PAGE_BASE_URL =
        "http://localhost/foo/bar"
      window.history.pushState({}, "", "/foo/bar/")
      widgetStateManager.sendUpdateWidgetsMessage(undefined)

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.pageName
      ).toBe("")
    })

    it("extracts pageName if StreamlitConfig.MAIN_PAGE_BASE_URL is set (non-main page)", () => {
      renderApp(getProps())
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      const connectionManager = getMockConnectionManager()

      globalThis.__mockStreamlitConfig.MAIN_PAGE_BASE_URL =
        "http://localhost/foo/bar"
      window.history.pushState({}, "", "/foo/bar/baz")
      widgetStateManager.sendUpdateWidgetsMessage(undefined)

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.pageName
      ).toBe("baz")
    })

    it("preserves query params from state when navigating to different page", async () => {
      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      const appPages = [
        {
          pageScriptHash: "toppage_hash",
          pageName: "streamlit app",
          urlPathname: "streamlit_app",
          isDefault: true,
        },
        {
          pageScriptHash: "subpage_hash",
          pageName: "page2",
          urlPathname: "page2",
        },
      ]

      // Because the page URL is already "/" pointing to the main page, no new history is pushed.
      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [],
        pageScriptHash: "toppage_hash",
      })
      sendForwardMessage("navigation", {
        appPages,
        pageScriptHash: "toppage_hash",
        sections: [],
        position: Navigation.Position.SIDEBAR,
      })
      sendForwardMessage("pageInfoChanged", {
        queryString: "foo=bar",
      })

      const navLinks = screen.queryAllByTestId("stSidebarNavLink")
      expect(navLinks).toHaveLength(2)

      const connectionManager = getMockConnectionManager()

      // Clear only the hostCommunicationMgr mock before navigation
      ;(hostCommunicationMgr.sendMessageToHost as Mock).mockClear()

      // Sidebar nav links can have pointer-events: none in this test context.
      const user = userEvent.setup({
        pointerEventsCheck: PointerEventsCheckLevel.Never,
      })
      await user.click(navLinks[1])

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript
          .pageScriptHash
      ).toBe("subpage_hash")

      // When navigating to a different page, non-embed and non-bound params
      // (like foo=bar) are cleared. Only embed params and bound widget params
      // are preserved.
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.queryString
      ).toBe("")

      // SET_QUERY_PARAM message is sent to update the URL (clearing foo=bar)
      const setQueryParamCalls = (
        hostCommunicationMgr.sendMessageToHost as Mock
      ).mock.calls.filter(call => call[0]?.type === "SET_QUERY_PARAM")
      expect(setQueryParamCalls).toHaveLength(1)
      expect(setQueryParamCalls[0][0].queryParams).toBe("")
    })

    describe("same-page st.page_link navigation", () => {
      let pushStateSpy: MockInstance

      beforeEach(() => {
        pushStateSpy = vi.spyOn(window.history, "pushState")
      })

      afterEach(() => {
        pushStateSpy.mockRestore()
      })

      const getSendMessageMock = (): Mock =>
        getMockConnectionManager().sendMessage as Mock

      const getSendMessageToHostMock = (): Mock =>
        getStoredValue<HostCommunicationManager>(HostCommunicationManager)
          .sendMessageToHost as Mock

      const getLastRerun = (): { queryString: string } =>
        getSendMessageMock().mock.calls.at(-1)?.[0].rerunScript

      const getSetQueryParamMessages = (): string[] =>
        getSendMessageToHostMock()
          .mock.calls.filter(call => call[0]?.type === "SET_QUERY_PARAM")
          .map(call => call[0].queryParams)

      /**
       * Renders the app at `url` on its main page, which shows a page link
       * to itself that carries `linkQueryString`, and returns the link. An
       * empty `linkQueryString` is an `st.page_link` without `query_params`.
       */
      const renderSamePageLink = async (
        url: string,
        linkQueryString: string
      ): Promise<HTMLElement> => {
        window.history.pushState({}, "", url)
        renderApp(getProps())

        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })
        sendForwardMessage("sessionStatusChanged", {
          runOnSave: false,
          scriptIsRunning: true,
        })
        sendNewSession({
          ...NEW_SESSION_JSON,
          appPages: [],
          pageScriptHash: "toppage_hash",
        })
        sendForwardMessage("navigation", {
          appPages: [
            {
              pageScriptHash: "toppage_hash",
              pageName: "streamlit app",
              urlPathname: "streamlit_app",
              isDefault: true,
            },
          ],
          pageScriptHash: "toppage_hash",
          sections: [],
          position: Navigation.Position.SIDEBAR,
        })
        sendForwardMessage(
          "delta",
          {
            type: "newElement",
            newElement: {
              type: "pageLink",
              pageLink: {
                page: "streamlit_app",
                label: "Same page link",
                pageScriptHash: "toppage_hash",
                external: false,
                queryString: linkQueryString,
              },
            },
          },
          { deltaPath: [0, 0], activeScriptHash: "toppage_hash" }
        )
        sendScriptFinished(
          ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY
        )

        const link = await screen.findByRole("link", {
          name: "Same page link",
        })
        pushStateSpy.mockClear()
        getSendMessageToHostMock().mockClear()
        getSendMessageMock().mockClear()
        return link
      }

      it("pushes the link's query params to the URL, state, and host", async () => {
        const link = await renderSamePageLink("/?foo=bar", "page=a")
        const user = userEvent.setup()

        await user.click(link)

        expect(getLastRerun().queryString).toBe("page=a")
        expect(pushStateSpy).toHaveBeenCalledTimes(1)
        expect(pushStateSpy).toHaveBeenCalledWith({}, "", "/?page=a")
        expect(getSetQueryParamMessages()).toEqual(["?page=a"])

        // Later widget reruns send the link's params, not the stale ones.
        getSendMessageMock().mockClear()
        getStoredValue<WidgetStateManager>(
          WidgetStateManager
        ).sendUpdateWidgetsMessage(undefined)
        expect(getLastRerun().queryString).toBe("page=a")
      })

      it("clears unbound query params when the link has none", async () => {
        const link = await renderSamePageLink("/?foo=bar", "")
        const user = userEvent.setup()

        await user.click(link)

        expect(getLastRerun().queryString).toBe("")
        expect(pushStateSpy).toHaveBeenCalledTimes(1)
        expect(pushStateSpy).toHaveBeenCalledWith({}, "", "/")
        expect(getSetQueryParamMessages()).toEqual([""])
      })

      it("keeps embed params in the URL and the rerun", async () => {
        const link = await renderSamePageLink(
          "/?embed=true&embed_options=show_toolbar&foo=bar",
          "page=a"
        )
        const user = userEvent.setup()

        await user.click(link)

        const expectedQueryString =
          "embed=true&embed_options=show_toolbar&page=a"
        expect(getLastRerun().queryString).toBe(expectedQueryString)
        expect(pushStateSpy).toHaveBeenCalledWith(
          {},
          "",
          `/?${expectedQueryString}`
        )
      })

      it("does not add a history entry when the query string is unchanged", async () => {
        const link = await renderSamePageLink("/?page=a", "page=a")
        const user = userEvent.setup()

        await user.click(link)

        expect(getLastRerun().queryString).toBe("page=a")
        expect(pushStateSpy).not.toHaveBeenCalled()
        // The host is still told, so embedding apps stay in sync.
        expect(getSetQueryParamMessages()).toEqual(["?page=a"])
      })

      it("keeps query params when a sidebar link to the current page is clicked", async () => {
        await renderSamePageLink("/?foo=bar", "page=a")
        sendForwardMessage("navigation", {
          appPages: [
            {
              pageScriptHash: "toppage_hash",
              pageName: "streamlit app",
              urlPathname: "streamlit_app",
              isDefault: true,
            },
            {
              pageScriptHash: "other_hash",
              pageName: "other page",
              urlPathname: "other_page",
              isDefault: false,
            },
          ],
          pageScriptHash: "toppage_hash",
          sections: [],
          position: Navigation.Position.SIDEBAR,
        })
        const user = userEvent.setup()

        await user.click(
          await screen.findByRole("link", { name: "streamlit app" })
        )

        // A sidebar click passes no query string, so the current params stay.
        expect(getLastRerun().queryString).toBe("foo=bar")
        expect(pushStateSpy).not.toHaveBeenCalled()
        expect(getSetQueryParamMessages()).toEqual([])
      })
    })
  })

  describe("App.onPageChange optimistic updates", () => {
    afterEach(() => {
      window.history.replaceState({}, "", "/")
    })

    const MULTIPAGE_APP_PAGES = [
      {
        pageScriptHash: "page1_hash",
        pageName: "Page 1",
        urlPathname: "page1",
        isDefault: true,
      },
      {
        pageScriptHash: "page2_hash",
        pageName: "Page 2",
        urlPathname: "page2",
      },
    ]

    const sendTextDelta = (
      body: string,
      deltaPath: number[],
      activeScriptHash: string
    ): void => {
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: { body, help: "" },
          },
        },
        { deltaPath, activeScriptHash }
      )
    }

    const setupMultipageApp = (options?: {
      isConnected?: boolean
      scriptIsRunning?: boolean
    }): {
      connectionManager: ReturnType<typeof getMockConnectionManager>
      hostCommunicationMgr: HostCommunicationManager
      page1Link: HTMLElement
      page2Link: HTMLElement
      user: ReturnType<typeof userEvent.setup>
    } => {
      const { isConnected = true, scriptIsRunning = false } = options ?? {}

      renderApp(getProps())
      const connectionManager = getMockConnectionManager(isConnected)
      if (isConnected) {
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })
      }

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      sendNewSession({
        ...NEW_SESSION_JSON,
        mainScriptHash: "main_hash",
        pageScriptHash: "page1_hash",
      })
      sendForwardMessage("navigation", {
        appPages: MULTIPAGE_APP_PAGES,
        pageScriptHash: "page1_hash",
        sections: [],
        position: Navigation.Position.SIDEBAR,
      })
      sendTextDelta("Common main-script content", [0, 0], "main_hash")
      sendTextDelta("Page 1 content", [0, 1], "page1_hash")
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning,
      })

      const navLinks = screen.getAllByTestId("stSidebarNavLink")
      expect(navLinks).toHaveLength(2)
      expect(screen.getByText("Common main-script content")).toBeVisible()
      expect(screen.getByText("Page 1 content")).toBeVisible()

      ;(hostCommunicationMgr.sendMessageToHost as Mock).mockClear()
      ;(connectionManager.sendMessage as Mock).mockClear()

      // Sidebar nav links can have pointer-events: none in this test context.
      const user = userEvent.setup({
        pointerEventsCheck: PointerEventsCheckLevel.Never,
      })

      return {
        connectionManager,
        hostCommunicationMgr,
        page1Link: navLinks[0],
        page2Link: navLinks[1],
        user,
      }
    }

    it("optimistically hides old page elements, updates active nav link, and sets RERUN_REQUESTED", async () => {
      const { hostCommunicationMgr, page1Link, page2Link, user } =
        setupMultipageApp()

      expect(page1Link).toHaveAttribute("aria-current", "page")
      expect(page2Link).not.toHaveAttribute("aria-current")

      await user.click(page2Link)

      // Optimistic updates take effect immediately before NewSession arrives.
      expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()
      expect(screen.getByText("Common main-script content")).toBeVisible()
      expect(page1Link).not.toHaveAttribute("aria-current")
      expect(page2Link).toHaveAttribute("aria-current", "page")
      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-script-state",
        ScriptRunState.RERUN_REQUESTED
      )
      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SCRIPT_RUN_STATE_CHANGED",
        scriptRunState: ScriptRunState.RERUN_REQUESTED,
      })
    })

    it.each([
      {
        label: "hides a page-local logo",
        activeScriptHash: "page1_hash",
        assertLogo: () => {
          expect(screen.queryByTestId("stSidebarLogo")).not.toBeInTheDocument()
        },
      },
      {
        label: "keeps a main-script logo visible",
        activeScriptHash: "main_hash",
        assertLogo: () => {
          expect(screen.getByTestId("stSidebarLogo")).toBeVisible()
        },
      },
    ])(
      "optimistically $label before NewSession arrives",
      async ({ activeScriptHash, assertLogo }) => {
        const { page2Link, user } = setupMultipageApp()

        sendForwardMessage(
          "logo",
          {
            image: "https://example.com/logo.png",
          },
          { activeScriptHash }
        )
        expect(screen.getByTestId("stSidebarLogo")).toBeVisible()

        await user.click(page2Link)

        assertLogo()
        expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()
        expect(screen.getByText("Common main-script content")).toBeVisible()
      }
    )

    it("accepts late deltas without rendering outgoing page content", async () => {
      const { page2Link, user } = setupMultipageApp()

      // Add a Page 1 fragment container at [0, 2] to verify late nested deltas
      // still find their parent block while the switch is pending.
      sendForwardMessage(
        "delta",
        {
          type: "addBlock",
          addBlock: { vertical: {}, allowEmpty: true },
          fragmentId: "frag_1",
        },
        { deltaPath: [0, 2], activeScriptHash: "page1_hash" }
      )
      sendTextDelta("Nested Page 1 content", [0, 2, 0], "page1_hash")
      expect(screen.getByText("Nested Page 1 content")).toBeVisible()

      await user.click(page2Link)
      expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()
      expect(
        screen.queryByText("Nested Page 1 content")
      ).not.toBeInTheDocument()
      expect(screen.getByText("Common main-script content")).toBeVisible()

      // The live tree still accepts late deltas that add a child to the hidden
      // block or append a new sibling, and keeps them hidden while the switch
      // is pending.
      sendTextDelta("Late nested Page 1 delta", [0, 2, 1], "page1_hash")
      sendTextDelta("Late trailing Page 1 delta", [0, 3], "page1_hash")
      expect(
        screen.queryByText("Late nested Page 1 delta")
      ).not.toBeInTheDocument()
      expect(
        screen.queryByText("Late trailing Page 1 delta")
      ).not.toBeInTheDocument()

      // An in-flight fragment NewSession and delta from the old page must not
      // clear pendingPageScriptHash or crash.
      sendNewSession(
        {
          ...NEW_SESSION_JSON,
          mainScriptHash: "main_hash",
          pageScriptHash: "page1_hash",
        },
        { scriptRunId: "fragment_run_id", fragmentIds: ["frag_1"] }
      )
      sendTextDelta("Late fragment delta", [0, 2, 2], "page1_hash")
      expect(screen.queryByText("Late fragment delta")).not.toBeInTheDocument()
      expect(page2Link).toHaveAttribute("aria-current", "page")

      // Full-app NewSession for Page 2 clears old page state and renders Page 2.
      sendNewSession(
        {
          ...NEW_SESSION_JSON,
          mainScriptHash: "main_hash",
          pageScriptHash: "page2_hash",
        },
        { scriptRunId: "page2_run_id", fragmentIds: [] }
      )
      sendTextDelta("Page 2 content", [0, 1], "page2_hash")

      expect(screen.getByText("Common main-script content")).toBeVisible()
      expect(screen.getByText("Page 2 content")).toBeVisible()
      expect(
        screen.queryByText("Late nested Page 1 delta")
      ).not.toBeInTheDocument()
      expect(
        screen.queryByText("Late trailing Page 1 delta")
      ).not.toBeInTheDocument()
      expect(screen.queryByText("Late fragment delta")).not.toBeInTheDocument()
    })

    it("keeps the optimistic nav highlight when an in-flight full-app NewSession for the previous page arrives", async () => {
      const { page1Link, page2Link, user } = setupMultipageApp()

      await user.click(page2Link)
      expect(page2Link).toHaveAttribute("aria-current", "page")
      expect(page1Link).not.toHaveAttribute("aria-current")

      // In-flight full-app NewSession from Page 1 and its completion must not
      // flash the highlight or elements back to Page 1.
      sendNewSession(
        {
          ...NEW_SESSION_JSON,
          mainScriptHash: "main_hash",
          pageScriptHash: "page1_hash",
        },
        { scriptRunId: "stale_page1_run_id", fragmentIds: [] }
      )
      sendTextDelta("Stale Page 1 rerun content", [0, 1], "page1_hash")
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: false,
      })

      expect(page2Link).toHaveAttribute("aria-current", "page")
      expect(page1Link).not.toHaveAttribute("aria-current")
      expect(
        screen.queryByText("Stale Page 1 rerun content")
      ).not.toBeInTheDocument()

      // Confirming full-app NewSession for Page 2 clears pending state and renders Page 2.
      sendNewSession(
        {
          ...NEW_SESSION_JSON,
          mainScriptHash: "main_hash",
          pageScriptHash: "page2_hash",
        },
        { scriptRunId: "page2_run_id", fragmentIds: [] }
      )
      sendTextDelta("Page 2 content", [0, 1], "page2_hash")

      expect(page2Link).toHaveAttribute("aria-current", "page")
      expect(screen.getByText("Page 2 content")).toBeVisible()
      expect(
        screen.queryByText("Stale Page 1 rerun content")
      ).not.toBeInTheDocument()
    })

    it("preserves page-change query param filtering when re-clicking the pending nav link before NewSession", async () => {
      window.history.replaceState({}, "", "/?foo=bar")
      const { connectionManager, hostCommunicationMgr, page2Link, user } =
        setupMultipageApp()

      sendForwardMessage("pageInfoChanged", {
        queryString: "foo=bar",
      })
      ;(hostCommunicationMgr.sendMessageToHost as Mock).mockClear()
      ;(connectionManager.sendMessage as Mock).mockClear()

      // Click the pending Page 2 nav link twice before NewSession arrives.
      await user.click(page2Link)
      await user.click(page2Link)

      const rerunCalls = (connectionManager.sendMessage as Mock).mock.calls
      expect(rerunCalls).toHaveLength(2)
      expect(rerunCalls[0][0].rerunScript.pageScriptHash).toBe("page2_hash")
      expect(rerunCalls[0][0].rerunScript.queryString).toBe("")
      expect(rerunCalls[1][0].rerunScript.pageScriptHash).toBe("page2_hash")
      expect(rerunCalls[1][0].rerunScript.queryString).toBe("")

      const setQueryParamCalls = (
        hostCommunicationMgr.sendMessageToHost as Mock
      ).mock.calls.filter(call => call[0]?.type === "SET_QUERY_PARAM")
      expect(setQueryParamCalls).toHaveLength(2)
      expect(setQueryParamCalls[0][0].queryParams).toBe("")
      expect(setQueryParamCalls[1][0].queryParams).toBe("")
    })

    it("preserves embed params and updates SET_QUERY_PARAM on back-to-back st.page_link clicks to the same destination before NewSession", async () => {
      window.history.replaceState({}, "", "/?embed=true&foo=bar")
      const { connectionManager, hostCommunicationMgr, user } =
        setupMultipageApp()

      // Render two main-script st.page_link elements targeting Page 2 with
      // different query_params so both stay mounted during the pending window.
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "pageLink",
            pageLink: {
              page: "page2",
              label: "Page 2 Tab 1",
              pageScriptHash: "page2_hash",
              queryString: "tab=1",
              external: false,
            },
          },
        },
        { deltaPath: [0, 2], activeScriptHash: "main_hash" }
      )
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "pageLink",
            pageLink: {
              page: "page2",
              label: "Page 2 Tab 2",
              pageScriptHash: "page2_hash",
              queryString: "tab=2",
              external: false,
            },
          },
        },
        { deltaPath: [0, 3], activeScriptHash: "main_hash" }
      )

      ;(hostCommunicationMgr.sendMessageToHost as Mock).mockClear()
      ;(connectionManager.sendMessage as Mock).mockClear()

      await user.click(
        await screen.findByRole("link", { name: "Page 2 Tab 1" })
      )
      await user.click(screen.getByRole("link", { name: "Page 2 Tab 2" }))

      const rerunCalls = (connectionManager.sendMessage as Mock).mock.calls
      expect(rerunCalls).toHaveLength(2)
      expect(rerunCalls[0][0].rerunScript.queryString).toBe("embed=true&tab=1")
      expect(rerunCalls[1][0].rerunScript.queryString).toBe("embed=true&tab=2")

      const setQueryParamCalls = (
        hostCommunicationMgr.sendMessageToHost as Mock
      ).mock.calls.filter(call => call[0]?.type === "SET_QUERY_PARAM")
      expect(setQueryParamCalls).toHaveLength(2)
      expect(setQueryParamCalls[0][0].queryParams).toBe("?embed=true&tab=1")
      expect(setQueryParamCalls[1][0].queryParams).toBe("?embed=true&tab=2")
    })

    it("restores the current page highlight and elements when navigating back to the current page before NewSession", async () => {
      const { page1Link, page2Link, user } = setupMultipageApp()

      await user.click(page2Link)
      expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()
      expect(page2Link).toHaveAttribute("aria-current", "page")

      await user.click(page1Link)
      expect(screen.getByText("Page 1 content")).toBeVisible()
      expect(page1Link).toHaveAttribute("aria-current", "page")
      expect(page2Link).not.toHaveAttribute("aria-current")
    })

    it("targets the pending page without leaking outgoing query params on implicit reruns from shared widgets before NewSession", async () => {
      window.history.replaceState({}, "", "/?foo=bar")
      const { connectionManager, page2Link, user } = setupMultipageApp()

      sendForwardMessage("pageInfoChanged", {
        queryString: "foo=bar",
      })
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "button",
            button: {
              id: "shared_btn",
              label: "Shared Button",
              default: false,
              help: "",
              formId: "",
              isFormSubmitter: false,
              type: "secondary",
              disabled: false,
            },
          },
        },
        { deltaPath: [0, 2], activeScriptHash: "main_hash" }
      )

      ;(connectionManager.sendMessage as Mock).mockClear()

      await user.click(page2Link)
      await user.click(
        await screen.findByRole("button", { name: "Shared Button" })
      )

      const rerunCalls = (connectionManager.sendMessage as Mock).mock.calls
      expect(rerunCalls).toHaveLength(2)
      expect(rerunCalls[0][0].rerunScript.pageScriptHash).toBe("page2_hash")
      expect(rerunCalls[0][0].rerunScript.queryString).toBe("")
      expect(rerunCalls[1][0].rerunScript.pageScriptHash).toBe("page2_hash")
      expect(rerunCalls[1][0].rerunScript.queryString).toBe("")
    })

    it("clears pending page state on disconnect without triggering a stale reconnect rerun", async () => {
      const { connectionManager, page1Link, page2Link, user } =
        setupMultipageApp()

      await user.click(page2Link)
      expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()
      expect(page2Link).toHaveAttribute("aria-current", "page")
      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-script-state",
        ScriptRunState.RERUN_REQUESTED
      )

      ;(connectionManager.sendMessage as Mock).mockClear()

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTING
        )
      })
      expect(screen.getByText("Page 1 content")).toBeVisible()
      expect(page1Link).toHaveAttribute("aria-current", "page")
      expect(page2Link).not.toHaveAttribute("aria-current")
      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-script-state",
        ScriptRunState.NOT_RUNNING
      )

      // Reconnecting must not send a stale rerun for Page 1.
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      expect(connectionManager.sendMessage).not.toHaveBeenCalled()
    })

    it("clears pending page state when pageNotFound is received", async () => {
      const { page1Link, page2Link, user } = setupMultipageApp()

      await user.click(page2Link)
      expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()
      expect(page2Link).toHaveAttribute("aria-current", "page")

      sendForwardMessage("pageNotFound", { pageName: "page2" })
      expect(screen.getByText("Page 1 content")).toBeVisible()
      expect(page1Link).not.toHaveAttribute("aria-current")
      expect(page2Link).not.toHaveAttribute("aria-current")
    })

    it("clears pending page state when scriptCompilationException is received", async () => {
      const { page1Link, page2Link, user } = setupMultipageApp()

      await user.click(page2Link)
      expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()
      expect(page2Link).toHaveAttribute("aria-current", "page")

      sendForwardMessage("sessionEvent", {
        type: "scriptCompilationException",
        scriptCompilationException: { message: "SyntaxError" },
      })
      expect(screen.getByText("Page 1 content")).toBeVisible()
      expect(page1Link).toHaveAttribute("aria-current", "page")
      expect(page2Link).not.toHaveAttribute("aria-current")
    })

    it("clears pending page state when a full-app NewSession arrives with an empty pageScriptHash", async () => {
      const { page1Link, page2Link, user } = setupMultipageApp()

      await user.click(page2Link)
      expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()
      expect(page2Link).toHaveAttribute("aria-current", "page")

      // Matches AppSession.handle_backmsg_exception sending NewSession("").
      sendNewSession(
        {
          ...NEW_SESSION_JSON,
          mainScriptHash: "main_hash",
          pageScriptHash: "",
        },
        { scriptRunId: "error_run_id", fragmentIds: [] }
      )
      sendTextDelta("Error message", [0, 1], "error_hash")

      expect(screen.getByText("Error message")).toBeVisible()
      expect(page1Link).not.toHaveAttribute("aria-current")
      expect(page2Link).not.toHaveAttribute("aria-current")
    })

    it("clears pending page state when an explicitly stopped run settles to idle", async () => {
      const { page1Link, page2Link, user } = setupMultipageApp({
        scriptIsRunning: true,
      })

      await user.click(page2Link)
      expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()
      expect(page2Link).toHaveAttribute("aria-current", "page")

      await user.click(await screen.findByRole("button", { name: "Stop" }))
      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-script-state",
        ScriptRunState.STOP_REQUESTED
      )

      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: false,
      })
      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-script-state",
        ScriptRunState.NOT_RUNNING
      )
      expect(screen.getByText("Page 1 content")).toBeVisible()
      expect(page1Link).toHaveAttribute("aria-current", "page")
      expect(page2Link).not.toHaveAttribute("aria-current")
    })

    it("keeps RUNNING on click and preserves the pending page through the old run's completion", async () => {
      const { page1Link, page2Link, user } = setupMultipageApp({
        scriptIsRunning: true,
      })

      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-script-state",
        ScriptRunState.RUNNING
      )

      await user.click(page2Link)

      // Keep scriptRunState as RUNNING so the server's eventual
      // scriptIsRunning=false transitions cleanly to NOT_RUNNING.
      expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()
      expect(page2Link).toHaveAttribute("aria-current", "page")
      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-script-state",
        ScriptRunState.RUNNING
      )

      // An in-flight scriptIsRunning=false from the previous run before Page 2's
      // NewSession arrives must not flash Page 1 back.
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: false,
      })
      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-script-state",
        ScriptRunState.NOT_RUNNING
      )
      expect(page2Link).toHaveAttribute("aria-current", "page")
      expect(page1Link).not.toHaveAttribute("aria-current")
      expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()

      // Confirming Page 2 NewSession clears pending state and renders Page 2.
      sendNewSession(
        {
          ...NEW_SESSION_JSON,
          mainScriptHash: "main_hash",
          pageScriptHash: "page2_hash",
        },
        { scriptRunId: "page2_run_id", fragmentIds: [] }
      )
      sendTextDelta("Page 2 content", [0, 1], "page2_hash")

      expect(page2Link).toHaveAttribute("aria-current", "page")
      expect(screen.getByText("Page 2 content")).toBeVisible()
      expect(screen.queryByText("Page 1 content")).not.toBeInTheDocument()
    })

    it.each([
      {
        scenario: "clicking the current page",
        isConnected: true,
        targetPage: "page1" as const,
      },
      {
        scenario: "disconnected from the server",
        isConnected: false,
        targetPage: "page2" as const,
      },
    ])(
      "does not optimistically update UI when $scenario",
      async ({ isConnected, targetPage }) => {
        const { hostCommunicationMgr, page1Link, page2Link, user } =
          setupMultipageApp({
            isConnected,
          })

        await user.click(targetPage === "page1" ? page1Link : page2Link)

        expect(screen.getByText("Page 1 content")).toBeVisible()
        expect(page1Link).toHaveAttribute("aria-current", "page")
        expect(page2Link).not.toHaveAttribute("aria-current")
        expect(screen.getByTestId("stApp")).toHaveAttribute(
          "data-test-script-state",
          ScriptRunState.NOT_RUNNING
        )
        expect(
          hostCommunicationMgr.sendMessageToHost
        ).not.toHaveBeenCalledWith(
          expect.objectContaining({ type: "SCRIPT_RUN_STATE_CHANGED" })
        )
      }
    )
  })

  describe("App.processThemeInput", () => {
    it("passing a custom theme adds the custom theme and removes preset themes", () => {
      // Simplest custom theme (no light/dark versions)
      const themeInput = new CustomThemeConfig({
        primaryColor: "blue",
      })

      const props = getProps()
      renderApp(props)

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: themeInput,
      })

      // Custom theme should be added
      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
      // Should have exactly one theme with name CUSTOM_THEME_NAME, and keepPresetThemes should be false
      expect(props.theme.addThemes).toHaveBeenCalledWith(
        [expect.objectContaining({ name: CUSTOM_THEME_NAME })],
        expect.objectContaining({ keepPresetThemes: false })
      )
      // Active theme should be set to the custom theme
      expect(props.theme.setTheme).toHaveBeenCalledWith(
        expect.objectContaining({ name: CUSTOM_THEME_NAME })
      )
    })

    it("passing a custom theme with light/dark versions adds both and removes preset themes", () => {
      const themeInput = new CustomThemeConfig({
        primaryColor: "blue",
        light: {
          primaryColor: "red",
        },
        dark: {
          primaryColor: "green",
        },
      })

      const props = getProps()
      renderApp(props)

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: themeInput,
      })

      // Check that 3 themes were added (light, dark, auto)
      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
      expect(props.theme.addThemes).toHaveBeenCalledWith(
        [
          expect.objectContaining({ name: CUSTOM_THEME_LIGHT_NAME }),
          expect.objectContaining({ name: CUSTOM_THEME_DARK_NAME }),
          expect.objectContaining({ name: CUSTOM_THEME_AUTO_NAME }),
        ],
        expect.objectContaining({ keepPresetThemes: false })
      )

      // Active theme should be set to the auto theme
      expect(props.theme.setTheme).toHaveBeenCalledWith(
        expect.objectContaining({
          name: CUSTOM_THEME_AUTO_NAME,
          themeInput: expect.objectContaining({
            primaryColor: "red",
          }),
        })
      )
    })

    it("calls setFonts when fontFaces are provided", () => {
      const fontFaces = [{ url: "test-url" }]
      const themeInput = new CustomThemeConfig({
        primaryColor: "blue",
        fontFaces,
      })

      const props = getProps()
      renderApp(props)

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: themeInput,
      })

      // Should have called setFonts
      expect(props.theme.setFonts).toHaveBeenCalledWith(themeInput)
    })

    it("doesn't call setFonts when fontFaces is empty", () => {
      const themeInput = new CustomThemeConfig({
        primaryColor: "blue",
        fontFaces: [],
      })

      const props = getProps()
      renderApp(props)

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: themeInput,
      })

      // Should not have called setFonts
      expect(props.theme.setFonts).not.toHaveBeenCalled()
    })

    it("calls setFonts when a fontSource is provided", () => {
      const fontSources = [
        {
          configName: "font",
          sourceUrl:
            "https://fonts.googleapis.com/css2?family=Inter&display=swap",
        },
      ]
      const themeInput = new CustomThemeConfig({
        primaryColor: "blue",
        fontSources,
      })

      const props = getProps()
      renderApp(props)

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: themeInput,
      })

      // Should have called setFonts
      expect(props.theme.setFonts).toHaveBeenCalledWith(themeInput)
    })

    it("doesn't call setFonts when fontSources is empty", () => {
      const themeInput = new CustomThemeConfig({
        primaryColor: "blue",
        fontSources: [],
      })

      const props = getProps()
      renderApp(props)

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: themeInput,
      })

      // Should not have called setFonts
      expect(props.theme.setFonts).not.toHaveBeenCalled()
    })

    it("sets active theme to Custom Theme when theme input has no light/dark configs", () => {
      // App receives a custom theme input with new session, no light/dark configs
      const themeInput = new CustomThemeConfig({
        primaryColor: "blue",
      })

      const props = getProps()
      renderApp(props)

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: themeInput,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
      expect(props.theme.setTheme).toHaveBeenCalledWith(
        expect.objectContaining({
          name: CUSTOM_THEME_NAME,
        })
      )
    })

    it("sets active theme based on system preference when theme input has light/dark configs - Custom Theme Light", () => {
      // Mock the system preference return value (light)
      Object.defineProperty(window, "matchMedia", {
        writable: true,
        value: vi.fn().mockImplementation(query => ({
          matches: query === "(prefers-color-scheme: light)", // Returns true for light
        })),
      })
      const themeInput = new CustomThemeConfig({
        primaryColor: "blue",
        light: {
          primaryColor: "lightblue",
        },
        dark: {
          primaryColor: "darkblue",
        },
      })

      const props = getProps()
      renderApp(props)

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: themeInput,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
      // Check that the auto theme is set, and that it is the custom light theme
      expect(props.theme.setTheme).toHaveBeenCalledWith(
        expect.objectContaining({
          name: CUSTOM_THEME_AUTO_NAME,
          themeInput: expect.objectContaining({
            primaryColor: "lightblue",
          }),
        })
      )
    })

    it("sets active theme based on system preference when theme input has light/dark configs - Custom Theme Dark", () => {
      // Mock the system preference return value (dark)
      Object.defineProperty(window, "matchMedia", {
        writable: true,
        value: vi.fn().mockImplementation(query => ({
          matches: query === "(prefers-color-scheme: dark)", // Returns true for dark
        })),
      })
      const themeInput = new CustomThemeConfig({
        primaryColor: "blue",
        light: {
          primaryColor: "lightblue",
        },
        dark: {
          primaryColor: "darkblue",
        },
      })

      const props = getProps()
      renderApp(props)

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: themeInput,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
      // Check that the auto theme is set, and that it is the custom dark theme
      expect(props.theme.setTheme).toHaveBeenCalledWith(
        expect.objectContaining({
          name: CUSTOM_THEME_AUTO_NAME,
          themeInput: expect.objectContaining({
            primaryColor: "darkblue",
          }),
        })
      )
    })

    describe("cached theme preference handling", () => {
      // These tests verify the fix for issue #13280
      // Testing a systematic 3x4 matrix of server configs vs cached preferences
      // Server configs: 1) No custom theme, 2) Single custom theme, 3) Light/Dark custom themes
      // Cache states: a) No cache, b) "Light" preset, c) "Custom Theme", d) "Custom Theme Light"

      describe("1) No custom theme from server/config", () => {
        it("a) with no cached preference - uses default theme", () => {
          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)

          const props = getProps()
          renderApp(props)

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: null,
          })

          expect(props.theme.addThemes).toHaveBeenCalledWith([])
          // Should not call setTheme when no custom theme and no cached custom theme
          expect(props.theme.setTheme).not.toHaveBeenCalled()
        })

        it("b) with 'Light' preset cached - preserves Light theme", () => {
          window.localStorage.setItem(
            LocalStore.ACTIVE_THEME,
            JSON.stringify("Light")
          )

          const props = getProps()
          props.theme.activeTheme = lightTheme

          renderApp(props)

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: null,
          })

          expect(props.theme.addThemes).toHaveBeenCalledWith([])
          expect(props.theme.setTheme).not.toHaveBeenCalled()

          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)
        })

        it("c) with 'Custom Theme' cached - resets to default", () => {
          window.localStorage.setItem(
            LocalStore.ACTIVE_THEME,
            JSON.stringify("System")
          )

          const props = getProps()
          props.theme.activeTheme = {
            name: CUSTOM_THEME_NAME,
            emotion: { ...lightTheme.emotion },
            themeInput: { primaryColor: "blue" },
          }

          renderApp(props)

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: null,
          })

          expect(props.theme.addThemes).toHaveBeenCalledWith([])
          // Should reset because cached custom theme no longer valid
          expect(props.theme.setTheme).toHaveBeenCalled()

          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)
        })

        it("d) with 'Custom Theme Light' cached - resets to default", () => {
          window.localStorage.setItem(
            LocalStore.ACTIVE_THEME,
            JSON.stringify("Light")
          )

          const props = getProps()
          props.theme.activeTheme = {
            name: CUSTOM_THEME_LIGHT_NAME,
            displayName: "Light",
            emotion: { ...lightTheme.emotion },
            themeInput: { primaryColor: "lightblue" },
          }

          renderApp(props)

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: null,
          })

          expect(props.theme.addThemes).toHaveBeenCalledWith([])
          // Should reset because cached custom theme no longer valid
          expect(props.theme.setTheme).toHaveBeenCalled()

          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)
        })
      })

      describe("2) Single custom theme from server/config", () => {
        it("a) with no cached preference - sets to Custom Theme", () => {
          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)

          const props = getProps()
          renderApp(props)

          const themeInput = new CustomThemeConfig({
            primaryColor: "blue",
          })

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: themeInput,
          })

          expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
          expect(props.theme.setTheme).toHaveBeenCalledWith(
            expect.objectContaining({ name: CUSTOM_THEME_NAME })
          )
        })

        it("b) with 'Light' preset cached - preserves Light theme", () => {
          window.localStorage.setItem(
            LocalStore.ACTIVE_THEME,
            JSON.stringify("Light")
          )

          const props = getProps()
          props.theme.activeTheme = lightTheme

          renderApp(props)

          const themeInput = new CustomThemeConfig({
            primaryColor: "blue",
          })

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: themeInput,
          })

          expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
          // Should switch to the single custom theme (preset themes removed when custom exists)
          expect(props.theme.setTheme).toHaveBeenCalledWith(
            expect.objectContaining({ name: CUSTOM_THEME_NAME })
          )

          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)
        })

        it("c) with 'Custom Theme' cached - preserves Custom Theme", () => {
          window.localStorage.setItem(
            LocalStore.ACTIVE_THEME,
            JSON.stringify("System")
          )

          const props = getProps()
          props.theme.activeTheme = {
            name: CUSTOM_THEME_NAME,
            emotion: { ...lightTheme.emotion },
            themeInput: { primaryColor: "blue" },
          }

          renderApp(props)

          const themeInput = new CustomThemeConfig({
            primaryColor: "blue",
          })

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: themeInput,
          })

          expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
          // Should set theme to update with full server config while preserving selection
          expect(props.theme.setTheme).toHaveBeenCalledWith(
            expect.objectContaining({ name: CUSTOM_THEME_NAME })
          )

          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)
        })

        it("d) with 'Custom Theme Light' cached - switches to Custom Theme", () => {
          window.localStorage.setItem(
            LocalStore.ACTIVE_THEME,
            JSON.stringify("Light")
          )

          const props = getProps()
          props.theme.activeTheme = {
            name: CUSTOM_THEME_LIGHT_NAME,
            displayName: "Light",
            emotion: { ...lightTheme.emotion },
            themeInput: { primaryColor: "lightblue" },
          }

          renderApp(props)

          const themeInput = new CustomThemeConfig({
            primaryColor: "blue",
          })

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: themeInput,
          })

          expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
          // Should set to the new single custom theme because old preference is invalid
          expect(props.theme.setTheme).toHaveBeenCalledWith(
            expect.objectContaining({ name: CUSTOM_THEME_NAME })
          )

          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)
        })
      })

      describe("3) Light/Dark custom themes from server/config", () => {
        it("a) with no cached preference - sets to Custom Theme Auto", () => {
          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)

          const props = getProps()
          renderApp(props)

          const themeInput = new CustomThemeConfig({
            primaryColor: "blue",
            light: { primaryColor: "lightblue" },
            dark: { primaryColor: "darkblue" },
          })

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: themeInput,
          })

          expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
          expect(props.theme.setTheme).toHaveBeenCalledWith(
            expect.objectContaining({ name: CUSTOM_THEME_AUTO_NAME })
          )
        })

        it("b) with 'Light' preset cached - preserves Light theme", () => {
          window.localStorage.setItem(
            LocalStore.ACTIVE_THEME,
            JSON.stringify("Light")
          )

          const props = getProps()
          props.theme.activeTheme = lightTheme

          renderApp(props)

          const themeInput = new CustomThemeConfig({
            primaryColor: "blue",
            light: { primaryColor: "lightblue" },
            dark: { primaryColor: "darkblue" },
          })

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: themeInput,
          })

          expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
          // Should map preset "Light" to "Custom Theme Light"
          expect(props.theme.setTheme).toHaveBeenCalledWith(
            expect.objectContaining({
              name: CUSTOM_THEME_LIGHT_NAME,
              displayName: "Light",
            })
          )

          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)
        })

        it("c) with 'Custom Theme' cached - switches to Custom Theme Auto", () => {
          window.localStorage.setItem(
            LocalStore.ACTIVE_THEME,
            JSON.stringify("System")
          )

          const props = getProps()
          props.theme.activeTheme = {
            name: CUSTOM_THEME_NAME,
            emotion: { ...lightTheme.emotion },
            themeInput: { primaryColor: "blue" },
          }

          renderApp(props)

          const themeInput = new CustomThemeConfig({
            primaryColor: "blue",
            light: { primaryColor: "lightblue" },
            dark: { primaryColor: "darkblue" },
          })

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: themeInput,
          })

          expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
          // Should set to auto theme because old single custom theme preference is invalid
          expect(props.theme.setTheme).toHaveBeenCalledWith(
            expect.objectContaining({ name: CUSTOM_THEME_AUTO_NAME })
          )

          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)
        })

        it("d) with 'Custom Theme Light' cached - preserves Custom Theme Light", () => {
          window.localStorage.setItem(
            LocalStore.ACTIVE_THEME,
            JSON.stringify("Light")
          )

          const props = getProps()
          props.theme.activeTheme = {
            name: CUSTOM_THEME_LIGHT_NAME,
            displayName: "Light",
            emotion: { ...lightTheme.emotion },
            themeInput: { primaryColor: "lightblue" },
          }

          renderApp(props)

          const themeInput = new CustomThemeConfig({
            primaryColor: "blue",
            light: { primaryColor: "lightblue" },
            dark: { primaryColor: "darkblue" },
          })

          sendNewSession({
            ...NEW_SESSION_JSON,
            customTheme: themeInput,
          })

          expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
          // Should set theme to update with full server config while preserving Light selection (FIX FOR #13280)
          expect(props.theme.setTheme).toHaveBeenCalledWith(
            expect.objectContaining({
              name: CUSTOM_THEME_LIGHT_NAME,
              displayName: "Light",
            })
          )

          window.localStorage.removeItem(LocalStore.ACTIVE_THEME)
        })
      })
    })
  })

  describe("embed_options with custom themes", () => {
    let prevWindowLocation: Location

    beforeEach(() => {
      window.localStorage.clear()
      prevWindowLocation = window.location
    })

    afterEach(() => {
      Object.defineProperty(window, "location", {
        value: prevWindowLocation,
        writable: true,
        configurable: true,
      })
    })

    const setLocationSearch = (search: string): void => {
      Object.defineProperty(window, "location", {
        value: {
          ...prevWindowLocation,
          search,
          href: `http://localhost/${search}`,
        },
        writable: true,
        configurable: true,
      })
    }

    const customTheme = new CustomThemeConfig({
      primaryColor: "blue",
      light: {
        backgroundColor: "white",
      },
      dark: {
        backgroundColor: "black",
      },
    })
    const cachedLightTheme: CachedTheme = "Light"
    const cachedDarkTheme: CachedTheme = "Dark"

    it("respects embed_options=light_theme over cached dark preference", () => {
      // Set cached theme to dark
      window.localStorage.setItem(
        LocalStore.ACTIVE_THEME,
        JSON.stringify(cachedDarkTheme)
      )

      // Mock query params with light_theme
      setLocationSearch("?embed=true&embed_options=light_theme")

      const props = getProps()
      renderApp(props)

      // Send custom theme config with light and dark sections
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme,
      })

      // Should apply Custom Theme Light (from embed_options), not Dark (from cache)
      expect(props.theme.setTheme).toHaveBeenCalled()
      const appliedTheme = vi.mocked(props.theme.setTheme).mock.calls[0][0]
      expect(appliedTheme.name).toBe(CUSTOM_THEME_LIGHT_NAME)
      expect(appliedTheme.emotion.colors.bgColor).toBe("white")
    })

    it("respects embed_options=dark_theme over cached light preference", () => {
      // Set cached theme to light
      window.localStorage.setItem(
        LocalStore.ACTIVE_THEME,
        JSON.stringify(cachedLightTheme)
      )

      // Mock query params with dark_theme
      setLocationSearch("?embed=true&embed_options=dark_theme")

      const props = getProps()
      renderApp(props)

      // Send custom theme config with light and dark sections
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme,
      })

      // Should apply Custom Theme Dark (from embed_options), not Light (from cache)
      expect(props.theme.setTheme).toHaveBeenCalled()
      const appliedTheme = vi.mocked(props.theme.setTheme).mock.calls[0][0]
      expect(appliedTheme.name).toBe(CUSTOM_THEME_DARK_NAME)
      expect(appliedTheme.emotion.colors.bgColor).toBe("black")
    })

    it("falls back to cached preference when no embed_options", () => {
      // Set cached theme to dark
      window.localStorage.setItem(
        LocalStore.ACTIVE_THEME,
        JSON.stringify(cachedDarkTheme)
      )

      // No query params
      setLocationSearch("")

      const props = getProps()
      renderApp(props)

      // Send custom theme config
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme,
      })

      // Should apply cached Custom Theme Dark
      expect(props.theme.setTheme).toHaveBeenCalled()
      const appliedTheme = vi.mocked(props.theme.setTheme).mock.calls[0][0]
      expect(appliedTheme.name).toBe(CUSTOM_THEME_DARK_NAME)
    })

    it("maps embed_options to preset theme when custom theme removed", () => {
      // Mock query params with dark_theme
      setLocationSearch("?embed=true&embed_options=dark_theme")

      const props = getProps()
      props.theme.activeTheme = {
        name: CUSTOM_THEME_DARK_NAME,
        displayName: "Dark",
        emotion: { ...darkTheme.emotion },
        themeInput: customTheme,
      }
      renderApp(props)

      // First send custom theme
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme,
      })

      vi.mocked(props.theme.setTheme).mockClear()

      // Then remove custom theme (send null)
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: null,
      })

      // Should apply preset Dark theme (respecting embed_options)
      expect(props.theme.setTheme).toHaveBeenCalled()
      const appliedTheme = vi.mocked(props.theme.setTheme).mock.calls[0][0]
      expect(appliedTheme.name).toBe("Dark")
    })
  })

  describe("App theme hash change detection", () => {
    it("detects changes when sidebar config is modified", () => {
      const props = getProps()
      renderApp(props)

      const theme1 = new CustomThemeConfig({
        primaryColor: "blue",
        sidebar: { backgroundColor: "white" },
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme1,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)

      const theme2 = new CustomThemeConfig({
        primaryColor: "blue",
        sidebar: { backgroundColor: "gray" }, // Different sidebar color
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme2,
      })

      // Should be called again because the hash changed
      expect(props.theme.addThemes).toHaveBeenCalledTimes(2)
    })

    it("detects changes when light section config is modified", () => {
      const props = getProps()
      renderApp(props)

      const theme1 = new CustomThemeConfig({
        primaryColor: "blue",
        light: { backgroundColor: "white" },
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme1,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)

      const theme2 = new CustomThemeConfig({
        primaryColor: "blue",
        light: { backgroundColor: "lightgray" }, // Different light background
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme2,
      })

      // Should be called again because the hash changed
      expect(props.theme.addThemes).toHaveBeenCalledTimes(2)
    })

    it("detects changes when dark section config is modified", () => {
      const props = getProps()
      renderApp(props)

      const theme1 = new CustomThemeConfig({
        primaryColor: "blue",
        dark: { backgroundColor: "black" },
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme1,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)

      const theme2 = new CustomThemeConfig({
        primaryColor: "blue",
        dark: { backgroundColor: "darkgray" }, // Different dark background
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme2,
      })

      // Should be called again because the hash changed
      expect(props.theme.addThemes).toHaveBeenCalledTimes(2)
    })

    it("detects changes when nested sidebar in light section is modified", () => {
      const props = getProps()
      renderApp(props)

      const theme1 = new CustomThemeConfig({
        primaryColor: "blue",
        light: {
          sidebar: { backgroundColor: "white" },
        },
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme1,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)

      const theme2 = new CustomThemeConfig({
        primaryColor: "blue",
        light: {
          sidebar: { backgroundColor: "lightgray" }, // Different nested sidebar
        },
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme2,
      })

      // Should be called again because the hash changed
      expect(props.theme.addThemes).toHaveBeenCalledTimes(2)
    })

    it("does not re-process theme when hash is unchanged", () => {
      const props = getProps()
      renderApp(props)

      const theme = new CustomThemeConfig({
        primaryColor: "blue",
        backgroundColor: "white",
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)

      // Send the same theme again
      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme,
      })

      // Should still only be called once (theme not re-processed)
      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
    })

    it("does not re-process when theme with same content but different key order is sent", () => {
      const props = getProps()
      renderApp(props)

      const theme1 = new CustomThemeConfig({
        primaryColor: "blue",
        backgroundColor: "white",
        textColor: "black",
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme1,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)

      // Create theme with same values but potentially different internal key order
      const theme2 = new CustomThemeConfig({
        textColor: "black",
        backgroundColor: "white",
        primaryColor: "blue",
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme2,
      })

      // Should still only be called once (hashes should match)
      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)
    })

    it("detects changes in font configuration", () => {
      const props = getProps()
      renderApp(props)

      const theme1 = new CustomThemeConfig({
        primaryColor: "blue",
        bodyFont: "Arial",
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme1,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)

      const theme2 = new CustomThemeConfig({
        primaryColor: "blue",
        bodyFont: "Helvetica", // Different font
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme2,
      })

      // Should be called again because the hash changed
      expect(props.theme.addThemes).toHaveBeenCalledTimes(2)
    })

    it("detects changes in array properties", () => {
      const props = getProps()
      renderApp(props)

      const theme1 = new CustomThemeConfig({
        primaryColor: "blue",
        headingFontSizes: ["2rem", "1.5rem", "1.25rem"],
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme1,
      })

      expect(props.theme.addThemes).toHaveBeenCalledTimes(1)

      const theme2 = new CustomThemeConfig({
        primaryColor: "blue",
        headingFontSizes: ["2rem", "1.5rem", "1rem"], // Different array value
      })

      sendNewSession({
        ...NEW_SESSION_JSON,
        customTheme: theme2,
      })

      // Should be called again because the hash changed
      expect(props.theme.addThemes).toHaveBeenCalledTimes(2)
    })
  })

  describe("App.handleScriptFinished", () => {
    it("will not increment cache count if session info is not set", () => {
      renderApp(getProps())

      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      const connectionManager = getMockConnectionManager()
      expect(
        connectionManager.incrementMessageCacheRunCount
      ).not.toHaveBeenCalled()
    })

    it("will not increment cache count if session info is not set and the script finished early", () => {
      renderApp(getProps())

      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN
      )

      const connectionManager = getMockConnectionManager()
      expect(
        connectionManager.incrementMessageCacheRunCount
      ).not.toHaveBeenCalled()
    })

    it("will not increment cache count if session info is set and the script finished early", () => {
      renderApp(getProps())
      sendNewSession(NEW_SESSION_JSON)
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN
      )

      const connectionManager = getMockConnectionManager()
      expect(
        connectionManager.incrementMessageCacheRunCount
      ).not.toHaveBeenCalled()
    })

    it("will increment cache count if session info is set", () => {
      renderApp(getProps())
      sendNewSession(NEW_SESSION_JSON)
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      const connectionManager = getMockConnectionManager()
      expect(
        connectionManager.incrementMessageCacheRunCount
      ).toHaveBeenCalledWith(0, [], 0)
    })

    it("reports the finished run's own request to the cache when a newer request is pending", () => {
      renderApp(getProps())
      const run = { scriptRunId: "run_a", fragmentIds: [], rerunRequestId: 1 }
      const connectionManager = getMockConnectionManager()
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)

      widgetStateManager.sendUpdateWidgetsMessage(undefined)
      sendNewSession(NEW_SESSION_JSON, run)
      widgetStateManager.sendUpdateWidgetsMessage(undefined)
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        run
      )

      expect(
        connectionManager.incrementMessageCacheRunCount
      ).toHaveBeenCalledExactlyOnceWith(0, [], 1)
    })

    it("cleans only the finished run after a later start has updated state", async () => {
      renderApp(getProps())
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "run_a",
        fragmentIds: ["frag_a"],
      })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage(
        "delta",
        {
          type: "addBlock",
          addBlock: { vertical: {}, allowEmpty: true },
          fragmentId: "frag_a",
        },
        { deltaPath: [0, 0], activeScriptHash: "page_script_hash" }
      )
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: { body: "stale nested from A", help: "" },
          },
          fragmentId: "frag_a",
        },
        { deltaPath: [0, 0, 0], activeScriptHash: "page_script_hash" }
      )

      // The enclosing fragment reruns without the nested child. The child
      // stays in the tree until that run's successful finish cleans it up.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "run_a2",
        fragmentIds: ["frag_a"],
      })
      sendForwardMessage(
        "delta",
        {
          type: "addBlock",
          addBlock: { vertical: {}, allowEmpty: true },
          fragmentId: "frag_a",
        },
        { deltaPath: [0, 0], activeScriptHash: "page_script_hash" }
      )

      // An unrelated fragment run starts before run_a2's finish arrives.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "run_b",
        fragmentIds: ["frag_b"],
      })
      sendForwardMessage(
        "delta",
        {
          type: "addBlock",
          addBlock: { vertical: {}, allowEmpty: true },
          fragmentId: "frag_b",
        },
        { deltaPath: [0, 1], activeScriptHash: "page_script_hash" }
      )
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: { type: "text", text: { body: "from B", help: "" } },
          fragmentId: "frag_b",
        },
        { deltaPath: [0, 1, 0], activeScriptHash: "page_script_hash" }
      )

      await waitFor(() => {
        expect(screen.getByText("stale nested from A")).toBeInTheDocument()
        expect(screen.getByText("from B")).toBeInTheDocument()
      })

      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        { scriptRunId: "run_a2", fragmentIds: ["frag_a"] }
      )

      await waitFor(() => {
        expect(
          screen.queryByText("stale nested from A")
        ).not.toBeInTheDocument()
      })
      expect(screen.getByText("from B")).toBeVisible()

      const connectionManager = getMockConnectionManager()
      expect(
        connectionManager.incrementMessageCacheRunCount
      ).toHaveBeenCalledWith(0, ["frag_a"], 0)
    })

    it.each([
      { runKind: "full-app", fragmentIds: [], fragmentId: undefined },
      { runKind: "fragment", fragmentIds: ["frag_a"], fragmentId: "frag_a" },
    ])(
      "keeps a later error run's nodes when a $runKind run finishes after it started",
      async ({ fragmentIds, fragmentId }) => {
        renderApp(getProps())
        sendNewSession(NEW_SESSION_JSON, {
          scriptRunId: "run_a",
          fragmentIds,
        })
        sendForwardMessage("navigation", NAVIGATION_JSON)

        // A BackMsg error while run_a executes sends an error run that
        // finishes right away. run_a keeps executing, so its later deltas
        // and its finish arrive after the error run's new_session.
        sendNewSession(NEW_SESSION_JSON, {
          scriptRunId: "run_error",
          fragmentIds: [],
        })
        sendScriptFinished(
          ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
          { scriptRunId: "run_error", fragmentIds: [] }
        )
        sendForwardMessage(
          "delta",
          {
            type: "newElement",
            newElement: {
              type: "text",
              text: { body: "error from BackMsg", help: "" },
            },
          },
          { deltaPath: [0, 0], activeScriptHash: "page_script_hash" }
        )
        sendForwardMessage(
          "delta",
          {
            type: "newElement",
            newElement: {
              type: "text",
              text: { body: "late output", help: "" },
            },
            fragmentId,
          },
          { deltaPath: [0, 1], activeScriptHash: "page_script_hash" }
        )
        await waitFor(() => {
          expect(screen.getByText("error from BackMsg")).toBeVisible()
        })

        sendScriptFinished(
          fragmentIds.length
            ? ForwardMsg.ScriptFinishedStatus
                .FINISHED_FRAGMENT_RUN_SUCCESSFULLY
            : ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
          { scriptRunId: "run_a", fragmentIds }
        )

        expect(screen.getByText("error from BackMsg")).toBeVisible()
        expect(screen.getByText("late output")).toBeVisible()
        expect(
          getMockConnectionManager().incrementMessageCacheRunCount
        ).toHaveBeenLastCalledWith(0, fragmentIds, 0)
      }
    )

    it("still skips stale-node cleanup for an interrupted run", async () => {
      renderApp(getProps())
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "run_a",
        fragmentIds: ["frag_a"],
      })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: { body: "kept during interrupt", help: "" },
          },
          fragmentId: "frag_a",
        },
        { deltaPath: [0, 0], activeScriptHash: "page_script_hash" }
      )
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "run_b",
        fragmentIds: ["frag_b"],
      })

      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN,
        { scriptRunId: "run_a", fragmentIds: ["frag_a"] }
      )

      await waitFor(() => {
        expect(screen.getByText("kept during interrupt")).toBeVisible()
      })
      expect(
        getMockConnectionManager().incrementMessageCacheRunCount
      ).not.toHaveBeenCalled()
    })

    it("keeps the page and skips cache aging when a run stops in its callbacks", async () => {
      renderApp(getProps())
      const sendText = (body: string, deltaPath: number[]): void =>
        sendForwardMessage(
          "delta",
          {
            type: "newElement",
            newElement: { type: "text", text: { body, help: "" } },
          },
          { deltaPath, activeScriptHash: "page_script_hash" }
        )

      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_a" })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendText("from the last full run", [0, 0])
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        { scriptRunId: "run_a" }
      )
      const connectionManager = getMockConnectionManager()
      vi.mocked(connectionManager.incrementMessageCacheRunCount).mockClear()

      // A widget callback writes an element, then calls st.stop().
      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_b" })
      sendText("written by a callback", [0, 1])
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_IN_CALLBACKS,
        { scriptRunId: "run_b" }
      )

      await waitFor(() => {
        expect(screen.getByText("written by a callback")).toBeVisible()
      })
      expect(screen.getByText("from the last full run")).toBeVisible()
      expect(
        connectionManager.incrementMessageCacheRunCount
      ).not.toHaveBeenCalled()
    })

    it("drops a fragment's old content when stopping callbacks redraw it", async () => {
      renderApp(getProps())
      const sendFragmentText = (body: string, deltaPath: number[]): void =>
        sendForwardMessage(
          "delta",
          {
            type: "newElement",
            newElement: { type: "text", text: { body, help: "" } },
            fragmentId: "dialog_content",
          },
          { deltaPath, activeScriptHash: "page_script_hash" }
        )
      // A stopping callback opens a dialog: its content is a fragment.
      const openDialog = (scriptRunId: string, ...rows: string[]): void => {
        sendNewSession(NEW_SESSION_JSON, { scriptRunId })
        sendForwardMessage(
          "delta",
          {
            type: "addBlock",
            addBlock: { vertical: {}, allowEmpty: true },
            fragmentId: "dialog_content",
          },
          { deltaPath: [0, 1], activeScriptHash: "page_script_hash" }
        )
        rows.forEach((row, index) => sendFragmentText(row, [0, 1, index]))
        sendFinishedInCallbacks({ scriptRunId }, ["dialog_content"])
      }

      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_a" })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: { type: "text", text: { body: "page", help: "" } },
        },
        { deltaPath: [0, 0], activeScriptHash: "page_script_hash" }
      )
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        { scriptRunId: "run_a" }
      )
      openDialog("run_b", "row 1", "delete row 1")
      await waitFor(() => {
        expect(screen.getByText("delete row 1")).toBeVisible()
      })
      const connectionManager = getMockConnectionManager()
      vi.mocked(connectionManager.incrementMessageCacheRunCount).mockClear()

      openDialog("run_c", "row 2")

      await waitFor(() => {
        expect(screen.queryByText("delete row 1")).not.toBeInTheDocument()
      })
      expect(screen.getByText("row 2")).toBeVisible()
      expect(screen.getByText("page")).toBeVisible()
      // Only the redrawn fragment's cached messages age.
      expect(
        connectionManager.incrementMessageCacheRunCount
      ).toHaveBeenCalledWith(0, ["dialog_content"], 0)
    })

    it("keeps a fragment's content when a stopping callback only updates a placeholder in it", async () => {
      renderApp(getProps())
      const sendFragmentText = (body: string, deltaPath: number[]): void =>
        sendForwardMessage(
          "delta",
          {
            type: "newElement",
            newElement: { type: "text", text: { body, help: "" } },
            fragmentId: "frag",
          },
          { deltaPath, activeScriptHash: "page_script_hash" }
        )

      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_a" })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage(
        "delta",
        {
          type: "addBlock",
          addBlock: { vertical: {}, allowEmpty: true },
          fragmentId: "frag",
        },
        { deltaPath: [0, 0], activeScriptHash: "page_script_hash" }
      )
      sendFragmentText("placeholder", [0, 0, 0])
      sendFragmentText("rest of the fragment", [0, 0, 1])
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        { scriptRunId: "run_a" }
      )

      // The fragment's widget callback writes into a captured placeholder,
      // then calls st.stop().
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "run_b",
        fragmentIds: ["frag"],
      })
      sendFragmentText("updated placeholder", [0, 0, 0])
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_IN_CALLBACKS,
        { scriptRunId: "run_b", fragmentIds: ["frag"] }
      )

      await waitFor(() => {
        expect(screen.getByText("updated placeholder")).toBeVisible()
      })
      expect(screen.getByText("rest of the fragment")).toBeVisible()
    })

    describe("when a fragment's stopping callback writes containers", () => {
      const sendFragmentDelta = (
        delta: Delta.$Properties,
        deltaPath: number[],
        fragmentId = "frag"
      ): void =>
        sendForwardMessage(
          "delta",
          { ...delta, fragmentId },
          { deltaPath, activeScriptHash: "page_script_hash" }
        )
      const textDelta = (body: string): Delta.$Properties => ({
        type: "newElement",
        newElement: { type: "text", text: { body, help: "" } },
      })
      const blockDelta: Delta.$Properties = {
        type: "addBlock",
        addBlock: { vertical: {}, allowEmpty: true },
      }

      /** Draws a fragment with a placeholder, then starts its widget's run. */
      const renderFragmentAndStartCallbackRun = (): void => {
        sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_a" })
        sendForwardMessage("navigation", NAVIGATION_JSON)
        sendFragmentDelta(blockDelta, [0, 0])
        sendFragmentDelta(textDelta("placeholder"), [0, 0, 0])
        sendFragmentDelta(textDelta("rest of the fragment"), [0, 0, 1])
        sendScriptFinished(
          ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
          { scriptRunId: "run_a" }
        )
        vi.mocked(
          getMockConnectionManager().incrementMessageCacheRunCount
        ).mockClear()
        // The callback runs stamped with the fragment's ID.
        sendNewSession(NEW_SESSION_JSON, {
          scriptRunId: "run_b",
          fragmentIds: ["frag"],
        })
      }

      it("keeps the fragment's other elements when the callback fills a placeholder with a container", async () => {
        renderApp(getProps())
        renderFragmentAndStartCallbackRun()

        sendFragmentDelta(blockDelta, [0, 0, 0])
        sendFragmentDelta(textDelta("in the new container"), [0, 0, 0, 0])
        sendFinishedInCallbacks({
          scriptRunId: "run_b",
          fragmentIds: ["frag"],
        })

        await waitFor(() => {
          expect(screen.getByText("in the new container")).toBeVisible()
        })
        expect(screen.getByText("rest of the fragment")).toBeVisible()
        // No fragment ran in the callback, so no cached messages age.
        expect(
          getMockConnectionManager().incrementMessageCacheRunCount
        ).not.toHaveBeenCalled()
      })

      it("keeps the fragment's other elements when the callback updates a placeholder and opens a dialog", async () => {
        renderApp(getProps())
        renderFragmentAndStartCallbackRun()

        sendFragmentDelta(textDelta("updated placeholder"), [0, 0, 0])
        // The dialog's own block carries the triggering fragment's ID, and its
        // content is the dialog's fragment, which ran in the callback.
        sendFragmentDelta(blockDelta, [0, 1])
        sendFragmentDelta(blockDelta, [0, 1, 0], "dialog")
        sendFragmentDelta(textDelta("dialog body"), [0, 1, 0, 0], "dialog")
        sendFinishedInCallbacks(
          { scriptRunId: "run_b", fragmentIds: ["frag"], rerunRequestId: 7 },
          ["dialog"]
        )

        await waitFor(() => {
          expect(screen.getByText("dialog body")).toBeVisible()
        })
        expect(screen.getByText("updated placeholder")).toBeVisible()
        expect(screen.getByText("rest of the fragment")).toBeVisible()
        // Only the dialog's cached messages age, not the fragment's.
        expect(
          getMockConnectionManager().incrementMessageCacheRunCount
        ).toHaveBeenCalledExactlyOnceWith(0, ["dialog"], 7)
      })
    })

    it("skips cleanup, cache aging, and widget completion for a finish without run identity", async () => {
      let appInstance: App | null = null
      render(
        <RootStyleProvider theme={getDefaultTheme()}>
          <WindowDimensionsProvider>
            <App
              {...getProps()}
              ref={instance => {
                appInstance = instance
              }}
            />
          </WindowDimensionsProvider>
        </RootStyleProvider>
      )
      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: { body: "kept without identity", help: "" },
          },
        },
        { deltaPath: [0, 0], activeScriptHash: "page_script_hash" }
      )
      // A full-app run that doesn't rewrite the element would clear it if
      // the identity-less finish were attributed to that run.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "different_script_run_id",
        fragmentIds: [],
      })
      await waitFor(() => {
        expect(screen.getByText("kept without identity")).toBeVisible()
      })
      const sequenceBefore = (appInstance as App | null)?.state
        .scriptRunFinishedSequence

      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        null
      )

      expect(screen.getByText("kept without identity")).toBeVisible()
      expect(
        getMockConnectionManager().incrementMessageCacheRunCount
      ).not.toHaveBeenCalled()
      expect(
        (appInstance as App | null)?.state.scriptRunFinishedSequence
      ).toBe(sequenceBefore)
    })

    describe("with fragment output dropped before delivery", () => {
      const renderAppWithRef = (): (() => App) => {
        let appInstance: App | null = null
        render(
          <RootStyleProvider theme={getDefaultTheme()}>
            <WindowDimensionsProvider>
              <App
                {...getProps()}
                ref={instance => {
                  appInstance = instance
                }}
              />
            </WindowDimensionsProvider>
          </RootStyleProvider>
        )
        return () => {
          if (!appInstance) {
            throw new Error("App did not mount")
          }
          return appInstance
        }
      }

      const sendFragmentFinish = (
        scriptRunId: string,
        fragmentIds: string[],
        droppedFragmentIds: string[] = []
      ): void =>
        sendForwardMessage(
          "scriptFinished",
          ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
          {
            run: { scriptRunId, fragmentIds },
            delivery: { droppedFragmentIds },
          }
        )

      /**
       * Renders one block with a child per fragment, then starts a rerun of
       * all of them that re-sends only the delivered fragments' blocks, so
       * every child is stale until that rerun's cleanup.
       */
      const renderStaleFragments = async (
        fragmentIds: string[],
        deliveredFragmentIds: string[]
      ): Promise<void> => {
        const sendBlock = (fragmentId: string, index: number): void =>
          sendForwardMessage(
            "delta",
            {
              type: "addBlock",
              addBlock: { vertical: {}, allowEmpty: true },
              fragmentId,
            },
            { deltaPath: [0, index], activeScriptHash: "page_script_hash" }
          )

        sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_1", fragmentIds })
        sendForwardMessage("navigation", NAVIGATION_JSON)
        fragmentIds.forEach((fragmentId, index) => {
          sendBlock(fragmentId, index)
          sendForwardMessage(
            "delta",
            {
              type: "newElement",
              newElement: {
                type: "text",
                text: { body: `stale from ${fragmentId}`, help: "" },
              },
              fragmentId,
            },
            {
              deltaPath: [0, index, 0],
              activeScriptHash: "page_script_hash",
            }
          )
        })

        sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_2", fragmentIds })
        fragmentIds.forEach((fragmentId, index) => {
          if (deliveredFragmentIds.includes(fragmentId)) {
            sendBlock(fragmentId, index)
          }
        })

        await waitFor(() => {
          fragmentIds.forEach(fragmentId => {
            expect(screen.getByText(`stale from ${fragmentId}`)).toBeVisible()
          })
        })
      }

      it("limits cleanup, cache aging, and widget acks to delivered fragments", async () => {
        const getApp = renderAppWithRef()
        await renderStaleFragments(["frag_a", "frag_b"], ["frag_a"])

        sendFragmentFinish("run_2", ["frag_a", "frag_b"], ["frag_b"])

        await waitFor(() => {
          expect(
            screen.queryByText("stale from frag_a")
          ).not.toBeInTheDocument()
        })
        // frag_b's dropped output is replaced by its own rerun, so its
        // previous content stays until then.
        expect(screen.getByText("stale from frag_b")).toBeVisible()
        expect(
          getMockConnectionManager().incrementMessageCacheRunCount
        ).toHaveBeenCalledWith(0, ["frag_a"], 0)
        expect(getApp().state.scriptRunFinishedFragmentIds).toEqual(["frag_a"])
      })

      it("keeps a dropped nested fragment's content until its own rerun cleans it up", async () => {
        renderApp(getProps())
        const sendBlock = (fragmentId: string, deltaPath: number[]): void =>
          sendForwardMessage(
            "delta",
            {
              type: "addBlock",
              addBlock: { vertical: {}, allowEmpty: true },
              fragmentId,
            },
            { deltaPath, activeScriptHash: "page_script_hash" }
          )
        const sendText = (
          body: string,
          fragmentId: string,
          deltaPath: number[]
        ): void =>
          sendForwardMessage(
            "delta",
            {
              type: "newElement",
              newElement: { type: "text", text: { body, help: "" } },
              fragmentId,
            },
            { deltaPath, activeScriptHash: "page_script_hash" }
          )

        // Parent fragment P renders nested fragment N and a sibling.
        sendNewSession(NEW_SESSION_JSON, {
          scriptRunId: "run_1",
          fragmentIds: ["frag_p"],
        })
        sendForwardMessage("navigation", NAVIGATION_JSON)
        sendBlock("frag_p", [0, 0])
        sendBlock("frag_n", [0, 0, 0])
        sendText("N content", "frag_n", [0, 0, 0, 0])
        sendText("N stale", "frag_n", [0, 0, 0, 1])
        sendText("P stale", "frag_p", [0, 0, 1])
        sendFragmentFinish("run_1", ["frag_p"])

        // P and N rerun together, and the server drops N's output because N
        // is about to rerun on its own.
        sendNewSession(NEW_SESSION_JSON, {
          scriptRunId: "run_2",
          fragmentIds: ["frag_p", "frag_n"],
        })
        sendBlock("frag_p", [0, 0])
        sendFragmentFinish("run_2", ["frag_p", "frag_n"], ["frag_n"])

        await waitFor(() => {
          expect(screen.queryByText("P stale")).not.toBeInTheDocument()
        })
        expect(screen.getByText("N content")).toBeVisible()
        expect(screen.getByText("N stale")).toBeVisible()

        sendNewSession(NEW_SESSION_JSON, {
          scriptRunId: "run_3",
          fragmentIds: ["frag_n"],
        })
        sendBlock("frag_n", [0, 0, 0])
        sendText("N content", "frag_n", [0, 0, 0, 0])
        sendFragmentFinish("run_3", ["frag_n"])

        await waitFor(() => {
          expect(screen.queryByText("N stale")).not.toBeInTheDocument()
        })
        expect(screen.getByText("N content")).toBeVisible()
      })

      it("skips cleanup and cache aging when every fragment's output was dropped", async () => {
        const getApp = renderAppWithRef()
        await renderStaleFragments(["frag_a"], [])
        const sequenceBefore = getApp().state.scriptRunFinishedSequence

        sendFragmentFinish("run_2", ["frag_a"], ["frag_a"])

        // An empty cleanup list would mean a full-app run, so the widget ack
        // keeps the run's own fragments.
        await waitFor(() => {
          expect(getApp().state.scriptRunFinishedSequence).toBe(
            sequenceBefore + 1
          )
        })
        expect(getApp().state.scriptRunFinishedFragmentIds).toEqual(["frag_a"])
        expect(screen.getByText("stale from frag_a")).toBeVisible()
        expect(
          getMockConnectionManager().incrementMessageCacheRunCount
        ).not.toHaveBeenCalled()
      })
    })

    it("will clear stale nodes if finished successfully", async () => {
      renderApp(getProps())
      // Run the script with one new element
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })
      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("navigation", NAVIGATION_JSON)
      // this message now belongs to this^ session
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: {
              body: "Here is some text",
              help: "",
            },
          },
        },
        { deltaPath: [0, 0], activeScriptHash: "random_hash" }
      )

      // start new session
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "different_script_run_id",
        fragmentIds: [],
      })

      await waitFor(() => {
        expect(screen.getByText("Here is some text")).toBeInTheDocument()
      })

      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "different_script_run_id",
          fragmentIds: [],
        }
      )

      await waitFor(() => {
        expect(screen.queryByText("Here is some text")).not.toBeInTheDocument()
      })
    })

    it("will not clear stale nodes if finished with rerun", async () => {
      renderApp(getProps())
      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("navigation", NAVIGATION_JSON)
      // Run the script with one new element
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })
      // these messages now belongs to this^ session
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: {
              body: "Here is some text",
              help: "",
            },
          },
        },
        { deltaPath: [0, 0] }
      )
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: {
              body: "Here is some other text",
              help: "",
            },
          },
        },
        { deltaPath: [0, 1] }
      )

      // start new session
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "different_script_run_id",
        fragmentIds: [],
      })

      // this message now belongs to this^ session. It overrides the first message of
      // the previous session because the same delta path is used
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: {
              body: "Here is some new text",
              help: "",
            },
          },
        },
        { deltaPath: [0, 0] }
      )

      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN
      )

      await waitFor(() => {
        expect(screen.getByText("Here is some new text")).toBeInTheDocument()
      })
      // this message was overridden because same delta-path was used be the 'new text' message
      await waitFor(() => {
        expect(screen.queryByText("Here is some text")).not.toBeInTheDocument()
      })
      await waitFor(() => {
        expect(screen.getByText("Here is some other text")).toBeInTheDocument()
      })

      // Finish the replacement run so stale nodes from the interrupted run are
      // cleared.
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        { scriptRunId: "different_script_run_id", fragmentIds: [] }
      )

      // this message was sent in the new session
      await waitFor(() => {
        expect(screen.getByText("Here is some new text")).toBeInTheDocument()
      })

      // this message was cleaned up because it was sent in the old session
      await waitFor(() => {
        expect(
          screen.queryByText("Here is some other text")
        ).not.toBeInTheDocument()
      })
    })

    it("logs a throwing script-finished handler and still runs later handlers", async () => {
      const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})
      try {
        let appInstance: App | null = null

        render(
          <RootStyleProvider theme={getDefaultTheme()}>
            <WindowDimensionsProvider>
              <App
                {...getProps()}
                ref={instance => {
                  appInstance = instance
                }}
              />
            </WindowDimensionsProvider>
          </RootStyleProvider>
        )

        expect(appInstance).not.toBeNull()

        const handlerError = new Error("handler boom")
        const throwingHandler = vi.fn(() => {
          throw handlerError
        })
        const laterHandler = vi.fn()

        act(() => {
          appInstance?.addScriptFinishedHandler(throwingHandler)
          appInstance?.addScriptFinishedHandler(laterHandler)
        })

        sendScriptFinished(
          ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY
        )

        await waitFor(() => {
          expect(laterHandler).toHaveBeenCalledTimes(1)
        })
        expect(throwingHandler).toHaveBeenCalledTimes(1)
        expect(logErrorSpy).toHaveBeenCalledWith(
          "Script finished handler failed",
          handlerError
        )
      } finally {
        logErrorSpy.mockRestore()
      }
    })

    it("does not run a script-finished handler after it is removed", async () => {
      const appRef: { current: App | null } = { current: null }
      render(
        <RootStyleProvider theme={getDefaultTheme()}>
          <WindowDimensionsProvider>
            <App {...getProps()} ref={appRef} />
          </WindowDimensionsProvider>
        </RootStyleProvider>
      )
      const removedHandler = vi.fn()
      const keptHandler = vi.fn()
      act(() => {
        appRef.current?.addScriptFinishedHandler(removedHandler)
        appRef.current?.addScriptFinishedHandler(keptHandler)
        appRef.current?.removeScriptFinishedHandler(removedHandler)
      })

      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      await waitFor(() => {
        expect(keptHandler).toHaveBeenCalledTimes(1)
      })
      expect(removedHandler).not.toHaveBeenCalled()
    })
  })

  describe("authRedirect handling", () => {
    let prevWindowLocation: Location
    let prevWindowParent: Window

    beforeEach(() => {
      prevWindowLocation = window.location
      prevWindowParent = window.parent
    })

    afterEach(() => {
      Object.defineProperty(window, "location", {
        value: prevWindowLocation,
        writable: true,
        configurable: true,
      })
      window.parent = prevWindowParent
    })

    it("redirects to the auth URL", () => {
      renderApp(getProps())

      // NOTE: The mocking must be done after mounting, but before `handleMessage` is called.
      // @ts-expect-error - location is required, so delete is a type error
      delete window.location
      // @ts-expect-error - partial Location is not assignable to string & Location
      window.location = {}

      sendForwardMessage("authRedirect", { url: "https://example.com" })

      expect(window.location.href).toBe("https://example.com")
    })

    it("sends a message to the host when in child frame", () => {
      renderApp(getProps())
      // A HACK to mock a condition in `isInChildFrame` util function.
      // @ts-expect-error - parent is required, so delete is a type error
      delete window.parent
      // @ts-expect-error - parent is typed as Window, not a partial
      window.parent = { postMessage: vi.fn() }

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      sendForwardMessage("authRedirect", { url: "https://example.com" })

      expect(
        hostCommunicationMgr.sendMessageToSameOriginHost
      ).toHaveBeenCalledWith({
        type: "REDIRECT_TO_URL",
        url: "https://example.com",
      })
    })
  })

  describe("iframe resizer", () => {
    let prevWindowParent: Window

    beforeEach(() => {
      prevWindowParent = window.parent
    })

    afterEach(() => {
      window.parent = prevWindowParent
      Reflect.deleteProperty(window, "iFrameResizer")
    })

    it("reports the bottom of the lowest tagged element as the content height", () => {
      // Simulate running inside an iframe so App installs window.iFrameResizer on mount.
      // @ts-expect-error - parent is typed as Window, not a partial
      window.parent = { postMessage: vi.fn() }
      renderApp(getProps())

      const bottoms = [120.2, 250.4]
      const taggedEls = bottoms.map(bottom => {
        const el = document.createElement("div")
        el.setAttribute("data-iframe-height", "")
        el.getBoundingClientRect = () => ({ bottom }) as DOMRect
        document.body.appendChild(el)
        return el
      })

      try {
        expect(window.iFrameResizer.heightCalculationMethod()).toBe(251)
      } finally {
        taggedEls.forEach(el => el.remove())
      }
    })

    it("does not install the resizer when the app is not in a child frame", () => {
      renderApp(getProps())

      expect(window.iFrameResizer).toBeUndefined()
    })
  })

  describe("window.streamlitDebug", () => {
    it.each([
      ["shutdownRuntime", { debugShutdownRuntime: true }],
      ["disconnectWebsocket", { debugDisconnectWebsocket: true }],
    ] as const)(
      "%s sends the matching debug BackMsg when connected",
      (method, expectedMsg) => {
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(true)

        window.streamlitDebug[method]()

        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
        expect(
          // @ts-expect-error - sendMessage is not typed as a vitest mock
          connectionManager.sendMessage.mock.calls[0][0].toJSON()
        ).toStrictEqual(expectedMsg)
      }
    )

    it.each(["shutdownRuntime", "disconnectWebsocket"] as const)(
      "%s does nothing when disconnected",
      method => {
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)

        window.streamlitDebug[method]()

        expect(connectionManager.sendMessage).not.toHaveBeenCalled()
      }
    )

    describe("clearForwardMsgCache", () => {
      let prevWindowLocation: Location

      beforeEach(() => {
        prevWindowLocation = window.location
      })

      afterEach(() => {
        Object.defineProperty(window, "location", {
          value: prevWindowLocation,
          writable: true,
          configurable: true,
        })
      })

      const attachMessageCache = (): Map<string, unknown> => {
        const messages = new Map<string, unknown>([["hash1", {}]])
        const connectionManager = getMockConnectionManager(true)
        Object.assign(connectionManager, {
          websocketConnection: { cache: { messages } },
        })
        return messages
      }

      it("clears the websocket message cache on localhost", () => {
        renderApp(getProps())
        const messages = attachMessageCache()

        window.streamlitDebug.clearForwardMsgCache()

        expect(messages.size).toBe(0)
      })

      it("leaves the message cache untouched when not on localhost", () => {
        renderApp(getProps())
        const messages = attachMessageCache()
        mockWindowLocation("myapp.streamlit.app")

        window.streamlitDebug.clearForwardMsgCache()

        expect(messages.size).toBe(1)
      })
    })
  })

  describe("Logo handling", () => {
    it("adds logo on receipt of logo ForwardMsg", () => {
      renderApp(getProps())

      sendForwardMessage(
        "logo",
        {
          image:
            "https://global.discourse-cdn.com/business7/uploads/streamlit/original/2X/8/8cb5b6c0e1fe4e4ebfd30b769204c0d30c332fec.png",
        },
        {
          activeScriptHash: "page_script_hash",
        }
      )

      expect(screen.getByTestId("stHeaderLogo")).toBeInTheDocument()
    })

    it("MPA V2 - will remove logo if activeScriptHash does not match", async () => {
      renderApp(getProps())

      // Trigger handleNavigation (MPA V2)
      sendForwardMessage("navigation", {
        appPages: [
          {
            pageScriptHash: "page_script_hash",
            pageName: "streamlit_app",
            isDefault: true,
          },
          { pageScriptHash: "other_page_script_hash", pageName: "Page 1" },
        ],
        pageScriptHash: "other_page_script_hash",
        position: Navigation.Position.HIDDEN,
      })

      // Logo outside common script
      sendForwardMessage(
        "logo",
        {
          image:
            "https://global.discourse-cdn.com/business7/uploads/streamlit/original/2X/8/8cb5b6c0e1fe4e4ebfd30b769204c0d30c332fec.png",
        },
        {
          activeScriptHash: "other_page_script_hash",
        }
      )
      expect(screen.getByTestId("stHeaderLogo")).toBeInTheDocument()

      // Trigger a new session with a different pageScriptHash
      sendNewSession({
        ...NEW_SESSION_JSON,
        pageScriptHash: "page_script_hash",
      })

      // Specifically did not send the scriptFinished here as that would handle cleanup based on scriptRunId
      // Cleanup for MPA V2 in filterMainScriptElements
      await waitFor(() => {
        expect(screen.queryByTestId("stHeaderLogo")).not.toBeInTheDocument()
      })
    })

    it("will remove logo if scriptRunId does not match", async () => {
      renderApp(getProps())

      sendForwardMessage(
        "logo",
        {
          image:
            "https://global.discourse-cdn.com/business7/uploads/streamlit/original/2X/8/8cb5b6c0e1fe4e4ebfd30b769204c0d30c332fec.png",
        },
        {
          activeScriptHash: "page_script_hash",
        }
      )

      expect(screen.getByTestId("stHeaderLogo")).toBeInTheDocument()

      // Trigger a new scriptRunId via new session
      sendNewSession(NEW_SESSION_JSON)

      // Trigger cleanup in script finished handler
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      // Since no logo is sent in this script run, logo must not be present in the script anymore
      // Stale logo should be removed
      await waitFor(() => {
        expect(screen.queryByTestId("stHeaderLogo")).not.toBeInTheDocument()
      })
    })

    it("will not clear logo as stale on fragment re-run", async () => {
      renderApp(getProps())

      // Initial script run, creates logo
      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("navigation", {
        appPages: [
          {
            pageScriptHash: "page_script_hash",
            pageName: "streamlit app",
            urlPathname: "streamlit_app",
            isDefault: true,
          },
        ],
        pageScriptHash: "page_script_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })
      sendForwardMessage(
        "logo",
        {
          image:
            "https://global.discourse-cdn.com/business7/uploads/streamlit/original/2X/8/8cb5b6c0e1fe4e4ebfd30b769204c0d30c332fec.png",
        },
        {
          activeScriptHash: "page_script_hash",
        }
      )
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)
      await waitFor(() => {
        expect(screen.getByTestId("stHeaderLogo")).toBeInTheDocument()
      })

      // Fragment run - logo is not sent, but should persist (triggers scriptRunId to be updated)
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "script_run_id",
        fragmentIds: ["myFragmentId"],
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        { scriptRunId: "script_run_id", fragmentIds: ["myFragmentId"] }
      )
      await waitFor(() => {
        expect(screen.getByTestId("stHeaderLogo")).toBeInTheDocument()
      })

      // Full re-run - logo is not sent, should be removed as stale (scriptRunId is different)
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "different_script_run_id",
        fragmentIds: [],
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "different_script_run_id",
          fragmentIds: [],
        }
      )
      await waitFor(() => {
        expect(screen.queryByTestId("stHeaderLogo")).not.toBeInTheDocument()
      })
    })
  })

  //   * handlePageNotFound has branching error messages depending on pageName
  describe("App.handlePageNotFound", () => {
    it("includes the missing page name in error modal message if available", () => {
      renderApp(getProps())
      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [
          {
            pageScriptHash: "page_hash",
            pageName: "streamlit app",
            urlPathname: "streamlit_app",
          },
        ],
        pageScriptHash: "page_hash",
      })
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      sendForwardMessage("pageNotFound", { pageName: "nonexistentPage" })
      expect(screen.getByText("Page not found")).toBeInTheDocument()
      expect(
        screen.getByText("You have requested page /nonexistentPage", {
          exact: false,
        })
      ).toBeInTheDocument()

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SET_CURRENT_PAGE_NAME",
        currentPageName: "",
        currentPageScriptHash: "page_hash",
      })
    })

    it("uses a more generic error message if no page name is available", () => {
      renderApp(getProps())
      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [
          {
            pageScriptHash: "page_hash",
            pageName: "streamlit app",
            urlPathname: "streamlit_app",
          },
        ],
        pageScriptHash: "page_hash",
      })
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      const sendMessageFunc = vi.spyOn(
        hostCommunicationMgr,
        "sendMessageToHost"
      )

      sendForwardMessage("pageNotFound", { pageName: "" })

      expect(screen.getByText("Page not found")).toBeInTheDocument()
      expect(
        screen.getByText(
          "The page that you have requested does not seem to exist",
          { exact: false }
        )
      ).toBeInTheDocument()
      expect(sendMessageFunc).toHaveBeenCalledWith({
        type: "SET_CURRENT_PAGE_NAME",
        currentPageName: "",
        currentPageScriptHash: "page_hash",
      })
    })
  })

  describe("App.handleDeltaMessage", () => {
    afterEach(() => {
      vi.restoreAllMocks()
    })

    it("renders something on the screen", async () => {
      renderApp(getProps())
      // Need to set up a Script ID
      sendNewSession(NEW_SESSION_JSON)
      // Need to set the script to running
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: {
              body: "Here is some text",
              help: "",
            },
          },
        },
        { deltaPath: [0, 0] }
      )

      // Delta Messages handle on a timer, so we make it async
      await waitFor(() => {
        expect(screen.getByText("Here is some text")).toBeInTheDocument()
      })
    })

    it.each([
      ["no metadata", null],
      ["an empty delta path", { deltaPath: [] }],
      ["a delta path without an index", { deltaPath: [0] }],
    ])(
      "logs and drops a delta with %s without unmounting the app",
      async (_description, metadata) => {
        const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})
        renderApp(getProps())
        sendNewSession(NEW_SESSION_JSON)
        sendForwardMessage("sessionStatusChanged", {
          runOnSave: false,
          scriptIsRunning: true,
        })
        sendForwardMessage(
          "delta",
          {
            type: "newElement",
            newElement: {
              type: "text",
              text: { body: "First element", help: "" },
            },
          },
          { deltaPath: [0, 0] }
        )
        expect(await screen.findByText("First element")).toBeVisible()

        sendForwardMessage(
          "delta",
          {
            type: "newElement",
            newElement: {
              type: "text",
              text: { body: "Malformed element", help: "" },
            },
          },
          metadata
        )

        expect(logErrorSpy).toHaveBeenCalledWith(
          "Dropping a newElement delta with a missing or invalid delta path."
        )
        expect(screen.queryByText("Malformed element")).not.toBeInTheDocument()
        expect(screen.getByTestId("stApp")).toBeVisible()
        expect(screen.getByText("First element")).toBeVisible()

        sendForwardMessage(
          "delta",
          {
            type: "newElement",
            newElement: {
              type: "text",
              text: { body: "Second element", help: "" },
            },
          },
          { deltaPath: [0, 1] }
        )

        expect(await screen.findByText("Second element")).toBeVisible()
        expect(screen.getByText("First element")).toBeVisible()
      }
    )
  })

  describe("AppSkeleton rendering and styling", () => {
    let originalLocation: Location

    beforeEach(() => {
      vi.useFakeTimers()
      originalLocation = window.location
    })

    afterEach(() => {
      vi.useRealTimers()
      Object.defineProperty(window, "location", {
        value: originalLocation,
        writable: true,
        configurable: true,
      })
    })

    it("renders AppSkeleton with correct container width styling during initial load", async () => {
      renderApp(getProps())

      expect(screen.queryByTestId("stAppSkeleton")).not.toBeInTheDocument()

      act(() => {
        vi.advanceTimersByTime(500)
      })

      await waitFor(() => {
        expect(screen.getByTestId("stAppSkeleton")).toBeVisible()
      })

      const skeletonElement = screen.getByTestId("stAppSkeleton")
      const elementContainer = skeletonElement.closest(
        '[data-testid="stElementContainer"]'
      )

      expect(elementContainer).toBeInTheDocument()
      expect(elementContainer).toHaveStyle("width: 100%")
    })

    it("shows skeleton with default V2 loading screen behavior", async () => {
      renderApp(getProps())

      // Skeleton should not be visible initially due to 500ms delay
      expect(screen.queryByTestId("stAppSkeleton")).not.toBeInTheDocument()

      act(() => {
        vi.advanceTimersByTime(500)
      })

      await waitFor(() => {
        expect(screen.getByTestId("stAppSkeleton")).toBeVisible()
      })
    })

    it("does not show skeleton when embedded with hide_loading_screen option", () => {
      // This tests the embedding use case where the host wants to hide loading screens
      Object.defineProperty(window, "location", {
        value: { search: "?embed_options=hide_loading_screen" },
        writable: true,
        configurable: true,
      })

      renderApp(getProps())

      act(() => {
        vi.advanceTimersByTime(1000)
      })

      // Skeleton should never appear when loading screen is hidden
      expect(screen.queryByTestId("stAppSkeleton")).not.toBeInTheDocument()
    })

    it("shows 'Please wait...' text when embedded with V1 loading screen", async () => {
      // This tests backwards compatibility for older embedding integrations
      Object.defineProperty(window, "location", {
        value: { search: "?embed_options=show_loading_screen_v1" },
        writable: true,
        configurable: true,
      })

      renderApp(getProps())

      // Should show "Please wait..." instead of skeleton for V1 compatibility
      await waitFor(() => {
        expect(screen.getByText("Please wait...")).toBeInTheDocument()
      })

      act(() => {
        vi.advanceTimersByTime(1000)
      })
      expect(screen.queryByTestId("stAppSkeleton")).not.toBeInTheDocument()
    })

    it("replaces skeleton with real content when app loads", async () => {
      renderApp(getProps())

      act(() => {
        vi.advanceTimersByTime(500)
      })

      await waitFor(() => {
        expect(screen.getByTestId("stAppSkeleton")).toBeVisible()
      })

      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: {
              body: "Real app content",
              help: "",
            },
          },
        },
        { deltaPath: [0, 0] }
      )

      await waitFor(() => {
        expect(screen.getByText("Real app content")).toBeVisible()
      })
      expect(screen.queryByTestId("stAppSkeleton")).not.toBeInTheDocument()
    })

    it("skeleton timing works correctly with multiple renders", async () => {
      const { unmount } = renderApp(getProps())

      // First render - advance time but not enough
      act(() => {
        vi.advanceTimersByTime(300)
      })
      expect(screen.queryByTestId("stAppSkeleton")).not.toBeInTheDocument()

      unmount()
      renderApp(getProps())

      expect(screen.queryByTestId("stAppSkeleton")).not.toBeInTheDocument()

      // Now advance past the full delay
      act(() => {
        vi.advanceTimersByTime(500)
      })

      await waitFor(() => {
        expect(screen.getByTestId("stAppSkeleton")).toBeVisible()
      })
    })
  })

  describe("App.handleAutoRerun and autoRerun interval handling", () => {
    beforeEach(() => {
      vi.useFakeTimers()
      vi.spyOn(global, "setInterval")
      vi.spyOn(global, "clearInterval")
    })

    it("sets interval to call sendUpdateWidgetsMessage", () => {
      renderApp(getProps())
      sendForwardMessage("autoRerun", {
        interval: 1.0,
        fragmentId: "myFragmentId",
      })

      expect(setInterval).toHaveBeenCalledWith(expect.any(Function), 1000)
    })

    it("clears intervals on handleNewSession message", () => {
      renderApp(getProps())
      sendForwardMessage("autoRerun", {
        interval: 1.0,
        fragmentId: "myFragmentId",
      })
      sendForwardMessage("autoRerun", {
        interval: 2.0,
        fragmentId: "myFragmentId",
      })

      expect(setInterval).toHaveBeenCalledWith(expect.any(Function), 1000)
      expect(setInterval).toHaveBeenCalledWith(expect.any(Function), 2000)

      sendNewSession({ ...NEW_SESSION_JSON })

      expect(clearInterval).toHaveBeenCalled()
      expect(clearInterval).toHaveBeenCalled()
    })

    it("triggers rerunScript with is_auto_rerun set to true", () => {
      // Since we mock the isEmbed function, we need to set its return value
      vi.mocked(isEmbed).mockReturnValue(false)
      renderApp(getProps())

      const connectionManager = getMockConnectionManager()
      act(() => {
        sendForwardMessage("autoRerun", {
          interval: 1.0,
          fragmentId: "myFragmentId",
        })
        vi.advanceTimersByTime(1000)
      })
      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].toJSON()
      ).toStrictEqual({
        rerunScript: {
          fragmentId: "myFragmentId",
          isAutoRerun: true,
          pageName: "",
          pageScriptHash: "",
          queryString: "",
          widgetStates: {},
          rerunRequestId: 1,
          contextInfo: {
            locale: "en-US",
            isEmbedded: false,
            timezone: "UTC",
            timezoneOffset: 0,
            url: "http://localhost:3000/",
            colorScheme: "light",
          },
        },
      })
    })

    it("does not accumulate duplicate timers when a fragment re-registers its auto-rerun", () => {
      vi.mocked(isEmbed).mockReturnValue(false)
      renderApp(getProps())

      const connectionManager = getMockConnectionManager()
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      // @ts-expect-error - sendMessage is a vi.fn mock in tests
      const callsBefore = connectionManager.sendMessage.mock.calls.length
      act(() => {
        // Register the same fragment twice, as happens when an ancestor
        // re-renders a run_every fragment.
        sendForwardMessage("autoRerun", {
          interval: 1.0,
          fragmentId: "myFragmentId",
        })
        sendForwardMessage("autoRerun", {
          interval: 1.0,
          fragmentId: "myFragmentId",
        })
        vi.advanceTimersByTime(1000)
      })

      // Only one interval should be active despite two registrations; without
      // deduping, two timers would each fire and send two messages per tick.
      expect(
        // @ts-expect-error - sendMessage is a vi.fn mock in tests
        connectionManager.sendMessage.mock.calls.length - callsBefore
      ).toBe(1)
    })

    it.each([
      ["FINISHED_IN_CALLBACKS", 1],
      ["FINISHED_SUCCESSFULLY", 0],
    ] as const)(
      "restores fragment timers only when a full run stops in its callbacks (%s)",
      (statusName, expectedTicks) => {
        vi.mocked(isEmbed).mockReturnValue(false)
        renderApp(getProps())

        const connectionManager = getMockConnectionManager()
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })
        sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_a" })
        sendForwardMessage("autoRerun", {
          interval: 1.0,
          fragmentId: "myFragmentId",
        })
        sendScriptFinished(
          ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
          { scriptRunId: "run_a" }
        )

        // The next full run's NewSession clears the timer. A run that completes
        // re-registers the fragments it renders, but one that stops in its
        // callbacks renders none.
        sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_b" })
        sendScriptFinished(ForwardMsg.ScriptFinishedStatus[statusName], {
          scriptRunId: "run_b",
        })

        const callsBefore = vi.mocked(connectionManager.sendMessage).mock.calls
          .length
        act(() => {
          vi.advanceTimersByTime(1000)
        })
        const fragmentTicks = vi
          .mocked(connectionManager.sendMessage)
          .mock.calls.slice(callsBefore)
          .filter(
            call => call[0].toJSON().rerunScript?.fragmentId === "myFragmentId"
          )
        expect(fragmentTicks).toHaveLength(expectedTicks)
      }
    )

    it("keeps a fragment timer that the stopping callbacks registered again", () => {
      vi.mocked(isEmbed).mockReturnValue(false)
      renderApp(getProps())

      const connectionManager = getMockConnectionManager()
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_a" })
      sendForwardMessage("autoRerun", {
        interval: 1.0,
        fragmentId: "myFragmentId",
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        { scriptRunId: "run_a" }
      )

      // A callback draws the fragment again with a slower `run_every`, then
      // calls st.stop().
      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_b" })
      sendForwardMessage("autoRerun", {
        interval: 2.0,
        fragmentId: "myFragmentId",
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_IN_CALLBACKS,
        { scriptRunId: "run_b" }
      )

      const callsBefore = vi.mocked(connectionManager.sendMessage).mock.calls
        .length
      const countTicks = (): number =>
        vi
          .mocked(connectionManager.sendMessage)
          .mock.calls.slice(callsBefore)
          .filter(
            call => call[0].toJSON().rerunScript?.fragmentId === "myFragmentId"
          ).length
      act(() => {
        vi.advanceTimersByTime(1000)
      })
      expect(countTicks()).toBe(0)
      act(() => {
        vi.advanceTimersByTime(1000)
      })
      expect(countTicks()).toBe(1)
    })

    it("drops the timer of a fragment that the stopping callbacks drew without run_every", () => {
      vi.mocked(isEmbed).mockReturnValue(false)
      renderApp(getProps())

      const connectionManager = getMockConnectionManager()
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_a" })
      sendForwardMessage("autoRerun", {
        interval: 1.0,
        fragmentId: "redrawnFragmentId",
      })
      sendForwardMessage("autoRerun", {
        interval: 1.0,
        fragmentId: "otherFragmentId",
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        { scriptRunId: "run_a" }
      )

      // A callback draws one fragment again with `run_every=None`, then calls
      // st.stop().
      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_b" })
      sendFinishedInCallbacks({ scriptRunId: "run_b" }, ["redrawnFragmentId"])

      const callsBefore = vi.mocked(connectionManager.sendMessage).mock.calls
        .length
      act(() => {
        vi.advanceTimersByTime(1000)
      })
      const tickedFragmentIds = vi
        .mocked(connectionManager.sendMessage)
        .mock.calls.slice(callsBefore)
        .map(call => call[0].toJSON().rerunScript?.fragmentId)
        .filter(fragmentId => fragmentId !== undefined)
      expect(tickedFragmentIds).toEqual(["otherFragmentId"])
    })

    it("restores fragment timers saved before an interrupted full run", () => {
      vi.mocked(isEmbed).mockReturnValue(false)
      renderApp(getProps())

      const connectionManager = getMockConnectionManager()
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_a" })
      sendForwardMessage("autoRerun", {
        interval: 1.0,
        fragmentId: "myFragmentId",
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        { scriptRunId: "run_a" }
      )

      // A newer interaction replaces run_b during its callbacks, and the run
      // that replaces it stops in its own callbacks.
      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_b" })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN,
        { scriptRunId: "run_b" }
      )
      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "run_c" })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_IN_CALLBACKS,
        { scriptRunId: "run_c" }
      )

      const callsBefore = vi.mocked(connectionManager.sendMessage).mock.calls
        .length
      act(() => {
        vi.advanceTimersByTime(1000)
      })
      const fragmentTicks = vi
        .mocked(connectionManager.sendMessage)
        .mock.calls.slice(callsBefore)
        .filter(
          call => call[0].toJSON().rerunScript?.fragmentId === "myFragmentId"
        )
      expect(fragmentTicks).toHaveLength(1)
    })

    it("ignores an auto-rerun message without a fragment id", () => {
      vi.mocked(isEmbed).mockReturnValue(false)
      renderApp(getProps())

      const connectionManager = getMockConnectionManager()
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      // @ts-expect-error - sendMessage is a vi.fn mock in tests
      const callsBefore = connectionManager.sendMessage.mock.calls.length
      act(() => {
        // Auto-reruns are always fragment-scoped; a message with no fragment id
        // must not register a timer (and two of them must not collide under an
        // empty-string key).
        sendForwardMessage("autoRerun", { interval: 1.0 })
        sendForwardMessage("autoRerun", { interval: 1.0 })
        vi.advanceTimersByTime(2000)
      })

      // No timer was registered, so no auto-rerun messages are sent.
      expect(
        // @ts-expect-error - sendMessage is a vi.fn mock in tests
        connectionManager.sendMessage.mock.calls.length - callsBefore
      ).toBe(0)
    })

    it("does not reset the countdown when a fragment re-registers with the same interval", () => {
      vi.mocked(isEmbed).mockReturnValue(false)
      renderApp(getProps())

      const connectionManager = getMockConnectionManager()
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      // @ts-expect-error - sendMessage is a vi.fn mock in tests
      const callsBefore = connectionManager.sendMessage.mock.calls.length
      act(() => {
        sendForwardMessage("autoRerun", {
          interval: 1.0,
          fragmentId: "myFragmentId",
        })
        vi.advanceTimersByTime(600)
        // An ancestor re-render re-sends the same auto-rerun before the interval
        // elapses. This must not restart the timer.
        sendForwardMessage("autoRerun", {
          interval: 1.0,
          fragmentId: "myFragmentId",
        })
        vi.advanceTimersByTime(500)
      })

      // The original countdown was preserved, so it fired ~1000ms after the
      // first registration. If re-registration had reset it, only 500ms would
      // have elapsed since the reset and nothing would have fired.
      expect(
        // @ts-expect-error - sendMessage is a vi.fn mock in tests
        connectionManager.sendMessage.mock.calls.length - callsBefore
      ).toBe(1)
    })

    it("restarts a fragment's timer when its interval changes", () => {
      vi.mocked(isEmbed).mockReturnValue(false)
      renderApp(getProps())

      const connectionManager = getMockConnectionManager()
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      // @ts-expect-error - sendMessage is a vi.fn mock in tests
      const callsBefore = connectionManager.sendMessage.mock.calls.length
      act(() => {
        // Start with a long interval, then re-register with a short one.
        sendForwardMessage("autoRerun", {
          interval: 10.0,
          fragmentId: "myFragmentId",
        })
        vi.advanceTimersByTime(500)
        sendForwardMessage("autoRerun", {
          interval: 0.1,
          fragmentId: "myFragmentId",
        })
        vi.advanceTimersByTime(250)
      })

      // The 10s timer was replaced by a 0.1s timer, which then fired. Had the
      // interval change been ignored, the 10s timer would not have fired yet.
      expect(
        // @ts-expect-error - sendMessage is a vi.fn mock in tests
        connectionManager.sendMessage.mock.calls.length - callsBefore
      ).toBeGreaterThanOrEqual(1)
    })

    it("cancels only the targeted fragment's timer on a stopAutoRerun message", () => {
      vi.mocked(isEmbed).mockReturnValue(false)
      renderApp(getProps())

      const connectionManager = getMockConnectionManager()
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      type SentRerun = { fragmentId?: string; isAutoRerun?: boolean }
      const autoRerunFragmentIdsSince = (
        fromIndex: number
      ): (string | undefined)[] => {
        // @ts-expect-error - sendMessage is a vi.fn mock in tests
        const calls = connectionManager.sendMessage.mock.calls as Array<
          [{ rerunScript?: SentRerun }]
        >
        return calls
          .slice(fromIndex)
          .map(call => call[0].rerunScript)
          .filter((rerunScript): rerunScript is SentRerun =>
            Boolean(rerunScript?.isAutoRerun)
          )
          .map(rerunScript => rerunScript.fragmentId)
      }

      act(() => {
        sendForwardMessage("autoRerun", {
          interval: 1.0,
          fragmentId: "fragmentA",
        })
        sendForwardMessage("autoRerun", {
          interval: 1.0,
          fragmentId: "fragmentB",
        })
        vi.advanceTimersByTime(1000)
      })
      expect(new Set(autoRerunFragmentIdsSince(0))).toEqual(
        new Set(["fragmentA", "fragmentB"])
      )

      // The server evicts fragmentA and tells the client to cancel its timer.
      // @ts-expect-error - sendMessage is a vi.fn mock in tests
      const callsBeforeStop = connectionManager.sendMessage.mock.calls.length
      act(() => {
        sendForwardMessage("stopAutoRerun", { fragmentIds: ["fragmentA"] })
        vi.advanceTimersByTime(2000)
      })

      const idsAfterStop = autoRerunFragmentIdsSince(callsBeforeStop)
      // fragmentB keeps ticking; fragmentA's timer was cancelled.
      expect(idsAfterStop.length).toBeGreaterThan(0)
      expect(idsAfterStop).not.toContain("fragmentA")
      expect(idsAfterStop.every(id => id === "fragmentB")).toBe(true)
    })

    it("does not mutate the render tree on stopAutoRerun", async () => {
      renderApp(getProps())
      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "text",
            text: { body: "evicted fragment content", help: "" },
          },
          fragmentId: "fragmentA",
        },
        { deltaPath: [0, 0], activeScriptHash: "page_script_hash" }
      )

      await waitFor(() => {
        expect(screen.getByText("evicted fragment content")).toBeVisible()
      })

      sendForwardMessage("stopAutoRerun", { fragmentIds: ["fragmentA"] })

      expect(screen.getByText("evicted fragment content")).toBeVisible()
    })
  })

  describe("App page-level run_every auto-rerun", () => {
    beforeEach(() => {
      vi.useFakeTimers()
      vi.mocked(isEmbed).mockReturnValue(false)
    })

    afterEach(() => {
      vi.useRealTimers()
    })

    const getSendMessageCount = (
      connectionManager: ConnectionManager
    ): number => vi.mocked(connectionManager.sendMessage).mock.calls.length

    const getPageAutoRerunCalls = (
      connectionManager: ConnectionManager,
      fromIndex = 0
    ): Array<Record<string, unknown>> =>
      vi
        .mocked(connectionManager.sendMessage)
        .mock.calls.slice(fromIndex)
        .map(
          call =>
            call[0].toJSON().rerunScript as Record<string, unknown> | undefined
        )
        .filter(
          (rerunScript): rerunScript is Record<string, unknown> =>
            Boolean(rerunScript?.isAutoRerun) &&
            rerunScript?.fragmentId === undefined
        )

    it("waits for a successful finish before arming and sends a full-page auto-rerun BackMsg", () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })

      // Must NOT fire mid-run before FINISHED_SUCCESSFULLY (slow-app safety).
      act(() => {
        vi.advanceTimersByTime(5000)
      })
      expect(getPageAutoRerunCalls(connectionManager)).toHaveLength(0)

      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      act(() => {
        vi.advanceTimersByTime(2000)
      })
      const reruns = getPageAutoRerunCalls(connectionManager)
      expect(reruns).toHaveLength(1)
      expect(reruns[0]).toMatchObject({
        isAutoRerun: true,
      })
      expect(reruns[0]).not.toHaveProperty("fragmentId")
    })

    it("handles additive, overriding, and disabling pageConfigChanged calls in one run", () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      // Set 2s, then chrome-only call omitting runEvery -> keeps 2s.
      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendForwardMessage("pageConfigChanged", { title: "Updated Title" })
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      act(() => {
        vi.advanceTimersByTime(2000)
      })
      expect(getPageAutoRerunCalls(connectionManager)).toHaveLength(1)

      // Next run overrides 2s -> 5s.
      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendForwardMessage("pageConfigChanged", { runEvery: 5 })
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      const callsAfterOverride = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(4999)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterOverride)
      ).toHaveLength(0)
      act(() => {
        vi.advanceTimersByTime(1)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterOverride)
      ).toHaveLength(1)

      // Next run sets 2s then explicitly disables with runEvery: 0.
      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendForwardMessage("pageConfigChanged", { runEvery: 0 })
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      const callsAfterDisable = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(10000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterDisable)
      ).toHaveLength(0)
    })

    it("clears the page timer on full NewSession when next run omits run_every", () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      // Next full run does not set run_every.
      sendNewSession(NEW_SESSION_JSON)
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      const callsBefore = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(6000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsBefore)
      ).toHaveLength(0)
    })

    it("preserves the page timer across fragment-only reruns and lets fragments update or disable it", () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_1",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 10 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_1",
          fragmentIds: [],
        }
      )

      // Advance 6s, then run a fragment that does not touch set_page_config.
      act(() => {
        vi.advanceTimersByTime(6000)
      })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_1",
        fragmentIds: ["fragA"],
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_1",
          fragmentIds: ["fragA"],
        }
      )

      // Only 4s more should trigger the original 10s countdown (not reset!).
      const callsBeforeTick = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(4000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsBeforeTick)
      ).toHaveLength(1)

      // Re-arm on the next full run, then have a fragment reapply the same 10s
      // interval mid-countdown: the existing countdown must be preserved.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_2",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 10 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_2",
          fragmentIds: [],
        }
      )

      act(() => {
        vi.advanceTimersByTime(6000)
      })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_same",
        fragmentIds: ["fragA"],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 10 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_same",
          fragmentIds: ["fragA"],
        }
      )

      const callsBeforeSameIntervalTick =
        getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(4000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsBeforeSameIntervalTick)
      ).toHaveLength(1)

      // Re-arm on full run, then have a fragment change the interval to 3s.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_3",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 10 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_3",
          fragmentIds: [],
        }
      )
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_change",
        fragmentIds: ["fragA"],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 3 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_change",
          fragmentIds: ["fragA"],
        }
      )

      const callsBeforeChangedTick = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(3000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsBeforeChangedTick)
      ).toHaveLength(1)

      // Re-arm on full run, then have a fragment explicitly disable with run_every=None.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_4",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 10 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_4",
          fragmentIds: [],
        }
      )
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_2",
        fragmentIds: ["fragA"],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 0 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_2",
          fragmentIds: ["fragA"],
        }
      )

      const callsAfterFragDisable = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(20000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterFragDisable)
      ).toHaveLength(0)
    })

    it("suspends the page timer when a full rerun is sent before NewSession arrives and re-arms after it finishes", async () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_1",
        fragmentIds: [],
      })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 1 })
      act(() => {
        getMockConnectionManagerProp("onMessage")(
          new ForwardMsg({
            delta: {
              type: "newElement",
              newElement: {
                type: "button",
                button: {
                  id: "btn_submit",
                  label: "Submit",
                  default: false,
                },
              },
            },
            metadata: {
              deltaPath: [0, 0],
              activeScriptHash: "page_script_hash",
            },
          })
        )
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_1",
          fragmentIds: [],
        }
      )
      await act(async () => {
        await vi.dynamicImportSettled()
      })

      // Advance almost to the 1s tick, then click the button before it fires.
      act(() => {
        vi.advanceTimersByTime(900)
      })
      const callsBeforeClick = getSendMessageCount(connectionManager)
      const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
      await user.click(screen.getByRole("button", { name: "Submit" }))
      const clickRerunCalls = vi
        .mocked(connectionManager.sendMessage)
        .mock.calls.slice(callsBeforeClick)
        .map(
          call =>
            call[0].toJSON().rerunScript as
              | {
                  isAutoRerun?: boolean
                  widgetStates?: {
                    widgets?: Array<{ id?: string; triggerValue?: boolean }>
                  }
                }
              | undefined
        )
        .filter(rerunScript => rerunScript !== undefined)
      expect(clickRerunCalls).toHaveLength(1)
      expect(clickRerunCalls[0].isAutoRerun).not.toBe(true)
      expect(clickRerunCalls[0].widgetStates?.widgets).toEqual(
        expect.arrayContaining([
          expect.objectContaining({
            id: "btn_submit",
            triggerValue: true,
          }),
        ])
      )

      // Before NewSession arrives, the suspended timer must NOT fire and
      // preempt the user's button-click rerun.
      const callsAfterClick = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(5000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterClick)
      ).toHaveLength(0)

      // Once the button-triggered run completes, the timer re-arms and fires
      // once, then stays suspended until that tick's run completes.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_2",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 1 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_2",
          fragmentIds: [],
        }
      )

      const callsAfterRearm = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(1000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterRearm)
      ).toHaveLength(1)

      // Still awaiting NewSession for the auto-rerun -> no second tick fires.
      act(() => {
        vi.advanceTimersByTime(5000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterRearm)
      ).toHaveLength(1)
    })

    it("defers page auto-rerun ticks while a user-initiated fragment rerun is pending or running and resumes once it finishes", async () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_1",
        fragmentIds: [],
      })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 1 })
      act(() => {
        getMockConnectionManagerProp("onMessage")(
          new ForwardMsg({
            delta: {
              type: "newElement",
              newElement: {
                type: "button",
                button: {
                  id: "frag_btn",
                  label: "Fragment Action",
                  default: false,
                },
              },
              fragmentId: "fragA",
            },
            metadata: {
              deltaPath: [0, 0],
              activeScriptHash: "page_script_hash",
            },
          })
        )
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_1",
          fragmentIds: [],
        }
      )
      await act(async () => {
        await vi.dynamicImportSettled()
      })

      // Click the fragment button right before the 1s page tick.
      act(() => {
        vi.advanceTimersByTime(900)
      })
      const callsBeforeClick = getSendMessageCount(connectionManager)
      const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
      await user.click(screen.getByRole("button", { name: "Fragment Action" }))

      const fragmentClickCalls = vi
        .mocked(connectionManager.sendMessage)
        .mock.calls.slice(callsBeforeClick)
        .map(
          call =>
            call[0].toJSON().rerunScript as
              | {
                  fragmentId?: string
                  isAutoRerun?: boolean
                  widgetStates?: {
                    widgets?: Array<{ id?: string; triggerValue?: boolean }>
                  }
                }
              | undefined
        )
        .filter(rerunScript => rerunScript !== undefined)
      expect(fragmentClickCalls).toHaveLength(1)
      expect(fragmentClickCalls[0].fragmentId).toBe("fragA")
      expect(fragmentClickCalls[0].isAutoRerun).not.toBe(true)
      expect(fragmentClickCalls[0].widgetStates?.widgets).toEqual(
        expect.arrayContaining([
          expect.objectContaining({
            id: "frag_btn",
            triggerValue: true,
          }),
        ])
      )

      // While waiting for fragment NewSession (RTT), page ticks must be skipped.
      const callsAfterClick = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(1500)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterClick)
      ).toHaveLength(0)

      // While the fragment is executing, page ticks remain deferred.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_1",
        fragmentIds: ["fragA"],
      })
      act(() => {
        vi.advanceTimersByTime(1500)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterClick)
      ).toHaveLength(0)

      // Once the user fragment run finishes, the existing page timer resumes.
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_1",
          fragmentIds: ["fragA"],
        }
      )
      act(() => {
        vi.advanceTimersByTime(1000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterClick)
      ).toHaveLength(1)
    })

    it("recovers page auto-refresh after disconnect and reconnect before NewSession arrives", () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_1",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_1",
          fragmentIds: [],
        }
      )
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: false,
      })

      // Tick sends a full rerun and suspends the timer before NewSession arrives.
      const callsBeforeTick = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(2000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsBeforeTick)
      ).toHaveLength(1)

      // Socket drops before sessionStatusChanged / NewSession arrives, then reconnects.
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTING
        )
      })
      const callsBeforeReconnect = getSendMessageCount(connectionManager)
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      // Reconnect must request a recovery full rerun so the timer re-arms.
      const reconnectReruns = vi
        .mocked(connectionManager.sendMessage)
        .mock.calls.slice(callsBeforeReconnect)
        .map(call => call[0].toJSON().rerunScript)
        .filter(Boolean)
      expect(reconnectReruns).toHaveLength(1)

      // Completing the recovery run re-arms the page auto-rerun timer.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_2",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_2",
          fragmentIds: [],
        }
      )

      const callsAfterRecovery = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(2000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterRecovery)
      ).toHaveLength(1)

      // Also recover when disconnecting after full-run NewSession but before
      // sessionStatusChanged(scriptIsRunning: true) arrives.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_3",
        fragmentIds: [],
      })
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTING
        )
      })
      const callsBeforeSecondReconnect = getSendMessageCount(connectionManager)
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      const secondReconnectReruns = vi
        .mocked(connectionManager.sendMessage)
        .mock.calls.slice(callsBeforeSecondReconnect)
        .map(call => call[0].toJSON().rerunScript)
        .filter(Boolean)
      expect(secondReconnectReruns).toHaveLength(1)
    })

    it("keeps fragment deferral isolated from interleaved fragment auto-reruns and older fragment finishes", async () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_1",
        fragmentIds: [],
      })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 1 })
      sendForwardMessage("autoRerun", {
        interval: 1,
        fragmentId: "fragA",
      })
      act(() => {
        getMockConnectionManagerProp("onMessage")(
          new ForwardMsg({
            delta: {
              type: "newElement",
              newElement: {
                type: "button",
                button: {
                  id: "frag_btn",
                  label: "Fragment Action",
                  default: false,
                },
              },
              fragmentId: "fragA",
            },
            metadata: {
              deltaPath: [0, 0],
              activeScriptHash: "page_script_hash",
            },
          })
        )
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_1",
          fragmentIds: [],
        }
      )
      await act(async () => {
        await vi.dynamicImportSettled()
      })

      // Click the fragment button before the page timer fires.
      act(() => {
        vi.advanceTimersByTime(500)
      })
      const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
      await user.click(screen.getByRole("button", { name: "Fragment Action" }))

      // An older queued fragment (fragB) finishing must NOT clear fragA's guard.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_b_old",
        fragmentIds: ["fragB"],
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_b_old",
          fragmentIds: ["fragB"],
        }
      )

      const callsAfterClick = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(1000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterClick)
      ).toHaveLength(0)

      // Now fragA's user run starts; while it executes, fragA's own auto-rerun
      // timer ticks (resetting hasReceivedNewSession = false).
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_a_user",
        fragmentIds: ["fragA"],
      })
      act(() => {
        vi.advanceTimersByTime(1000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterClick)
      ).toHaveLength(0)

      // When frag_a_user finishes, page auto-rerun must resume even though
      // hasReceivedNewSession was reset by the interleaved fragment auto-rerun.
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_a_user",
          fragmentIds: ["fragA"],
        }
      )
      act(() => {
        vi.advanceTimersByTime(1000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterClick)
      ).toHaveLength(1)
    })

    it("skips a page auto-rerun tick while WidgetStateManager has a pending batched trigger flush", async () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_1",
        fragmentIds: [],
      })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 1 })
      act(() => {
        getMockConnectionManagerProp("onMessage")(
          new ForwardMsg({
            delta: {
              type: "newElement",
              newElement: {
                type: "button",
                button: {
                  id: "btn_submit",
                  label: "Submit",
                  default: false,
                },
              },
            },
            metadata: {
              deltaPath: [0, 0],
              activeScriptHash: "page_script_hash",
            },
          })
        )
      })
      await act(async () => {
        await vi.dynamicImportSettled()
      })

      const submitButton = screen.getByRole("button", { name: "Submit" })
      // Schedule a synchronous DOM click at t=1000ms BEFORE arming the 1s page
      // timer so the click queues WidgetStateManager's setTimeout(0) flush
      // right before the page setInterval callback runs at the same timestamp.
      setTimeout(() => {
        submitButton.click()
      }, 1000)

      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_1",
          fragmentIds: [],
        }
      )

      const callsBefore = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(1000)
        // Flush WidgetStateManager's setTimeout(0) scheduled at t=1000ms.
        vi.advanceTimersByTime(1)
      })

      // The trigger must be sent exactly once (by the batched flush), with no
      // duplicate trigger or auto-rerun tick.
      const rerunScripts = vi
        .mocked(connectionManager.sendMessage)
        .mock.calls.slice(callsBefore)
        .map(
          call =>
            call[0].toJSON().rerunScript as
              | {
                  isAutoRerun?: boolean
                  widgetStates?: {
                    widgets?: Array<{ id?: string; triggerValue?: boolean }>
                  }
                }
              | undefined
        )
        .filter(rerunScript => rerunScript !== undefined)

      expect(rerunScripts).toHaveLength(1)
      expect(rerunScripts[0].isAutoRerun).not.toBe(true)
      expect(rerunScripts[0].widgetStates?.widgets).toEqual(
        expect.arrayContaining([
          expect.objectContaining({
            id: "btn_submit",
            triggerValue: true,
          }),
        ])
      )
    })

    it("preserves set_page_config(run_every=None) across a fragment st.rerun(scope='fragment')", () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_1",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_1",
          fragmentIds: [],
        }
      )

      // Fragment disables run_every then triggers st.rerun(scope="fragment").
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_1",
        fragmentIds: ["fragA"],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 0 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN,
        {
          scriptRunId: "frag_1",
          fragmentIds: ["fragA"],
        }
      )

      // Follow-up fragment run does not call set_page_config again.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_2",
        fragmentIds: ["fragA"],
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_2",
          fragmentIds: ["fragA"],
        }
      )

      const callsAfterDisable = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(10000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterDisable)
      ).toHaveLength(0)
    })

    it("restores the suspended page timer when a top-level interaction redirects into a keyed fragment rerun", async () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_1",
        fragmentIds: [],
      })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      act(() => {
        getMockConnectionManagerProp("onMessage")(
          new ForwardMsg({
            delta: {
              type: "newElement",
              newElement: {
                type: "button",
                button: {
                  id: "btn_redirect",
                  label: "Refresh chart",
                  default: false,
                },
              },
            },
            metadata: {
              deltaPath: [0, 0],
              activeScriptHash: "page_script_hash",
            },
          })
        )
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_1",
          fragmentIds: [],
        }
      )
      await act(async () => {
        await vi.dynamicImportSettled()
      })

      // Click top-level button -> sends full rerun, suspending the 2s timer.
      const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
      await user.click(screen.getByRole("button", { name: "Refresh chart" }))

      // Callback invokes st.rerun("charts"): full run ends early before body,
      // then the keyed fragment runs and finishes without calling set_page_config.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_redirected",
        fragmentIds: [],
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN,
        {
          scriptRunId: "full_redirected",
          fragmentIds: [],
        }
      )
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_charts",
        fragmentIds: ["charts"],
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_charts",
          fragmentIds: ["charts"],
        }
      )

      const callsAfterRedirect = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(2000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterRedirect)
      ).toHaveLength(1)
    })

    it("restores the suspended page timer when a top-level interaction stops in its callbacks", async () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "full_1" })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendForwardMessage(
        "delta",
        {
          type: "newElement",
          newElement: {
            type: "button",
            button: { id: "btn_stop", label: "Stop here", default: false },
          },
        },
        { deltaPath: [0, 0], activeScriptHash: "page_script_hash" }
      )
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        { scriptRunId: "full_1" }
      )
      await act(async () => {
        await vi.dynamicImportSettled()
      })

      // Click top-level button -> sends full rerun, suspending the 2s timer.
      const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
      await user.click(screen.getByRole("button", { name: "Stop here" }))

      // The button's callback calls st.stop(), so the run ends in its
      // callbacks without running the script or calling set_page_config.
      sendNewSession(NEW_SESSION_JSON, { scriptRunId: "full_stopped" })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_IN_CALLBACKS,
        { scriptRunId: "full_stopped" }
      )

      const callsAfterStop = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(2000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterStop)
      ).toHaveLength(1)
    })

    it("keeps the user-fragment tick deferral guard active across st.rerun(scope='fragment')", async () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_1",
        fragmentIds: [],
      })
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 1 })
      act(() => {
        getMockConnectionManagerProp("onMessage")(
          new ForwardMsg({
            delta: {
              type: "newElement",
              newElement: {
                type: "button",
                button: {
                  id: "frag_rerun_btn",
                  label: "Pause in fragment",
                  default: false,
                },
              },
              fragmentId: "fragA",
            },
            metadata: {
              deltaPath: [0, 0],
              activeScriptHash: "page_script_hash",
            },
          })
        )
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_1",
          fragmentIds: [],
        }
      )
      await act(async () => {
        await vi.dynamicImportSettled()
      })

      const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
      await user.click(
        screen.getByRole("button", { name: "Pause in fragment" })
      )

      // Fragment starts, calls st.rerun(scope="fragment") -> FINISHED_EARLY_FOR_RERUN.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_early_1",
        fragmentIds: ["fragA"],
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN,
        {
          scriptRunId: "frag_early_1",
          fragmentIds: ["fragA"],
        }
      )

      // Follow-up fragment run starts (even for a different keyed fragment such
      // as st.rerun("fragB")); page timer must stay deferred while it runs, and
      // resume cleanly once it finishes without leaving fragA stuck pending.
      const callsBeforeFollowup = getSendMessageCount(connectionManager)
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_early_2",
        fragmentIds: ["fragB"],
      })
      act(() => {
        vi.advanceTimersByTime(1500)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsBeforeFollowup)
      ).toHaveLength(0)

      // Once the follow-up fragment finishes, page auto-rerun resumes.
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_early_2",
          fragmentIds: ["fragB"],
        }
      )
      act(() => {
        vi.advanceTimersByTime(1000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsBeforeFollowup)
      ).toHaveLength(1)
    })

    it("does not re-arm the page timer when Stop is requested mid-run", async () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_stopped",
        fragmentIds: [],
      })
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })

      // Advance past StatusWidget's initial delay so the Stop button renders.
      act(() => {
        vi.advanceTimersByTime(600)
      })

      const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
      await user.click(screen.getByRole("button", { name: "Stop" }))
      expect(
        vi
          .mocked(connectionManager.sendMessage)
          .mock.calls.some(call => call[0].toJSON().stopScript === true)
      ).toBe(true)

      // Even if an in-flight PageConfig and FINISHED_SUCCESSFULLY arrive for
      // the stopped run, the timer must not arm.
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_stopped",
          fragmentIds: [],
        }
      )
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: false,
      })
      // A fragment run after Stop (e.g. from a fragment run_every timer) that
      // calls set_page_config(run_every=...) must not re-arm the page timer
      // before the next full app rerun.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_after_stop",
        fragmentIds: ["fragA"],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_after_stop",
          fragmentIds: ["fragA"],
        }
      )

      const callsAfterStop = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(10000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterStop)
      ).toHaveLength(0)

      // A subsequent run can arm the page timer normally again.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_after_stop",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_after_stop",
          fragmentIds: [],
        }
      )

      const callsAfterRestart = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(2000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterRestart)
      ).toHaveLength(1)
    })

    it("does not let a stale fragment finish re-arm the suspended page timer before the full run's NewSession", () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_1",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_1",
          fragmentIds: [],
        }
      )

      // The page tick requests a full rerun, which suspends the page timer.
      const callsBeforeTick = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(2000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsBeforeTick)
      ).toHaveLength(1)

      // An older fragment run's NewSession and finish arrive before the full
      // run's NewSession. They must not restore the suspended timer.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_stale",
        fragmentIds: ["fragA"],
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_stale",
          fragmentIds: ["fragA"],
        }
      )

      const callsAfterStaleFinish = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(4000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterStaleFinish)
      ).toHaveLength(0)

      // The full run still re-arms the timer once it finishes.
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_2",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_2",
          fragmentIds: [],
        }
      )

      const callsAfterFullRun = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(2000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterFullRun)
      ).toHaveLength(1)
    })

    it("arms the page timer even when a fragment auto-rerun fires while the full run is in flight", () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "full_1",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 10 })
      // A fast fragment registers its AutoRerun while the full run is still running.
      sendForwardMessage("autoRerun", {
        interval: 2,
        fragmentId: "fragA",
      })

      // Fragment auto-rerun fires mid-run, clearing hasReceivedNewSession.
      act(() => {
        vi.advanceTimersByTime(2000)
      })

      // Full run finishes (not preempted by the fragment rerun), then queued
      // fragment runs and finishes.
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "full_1",
          fragmentIds: [],
        }
      )
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "frag_1",
        fragmentIds: ["fragA"],
      })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY,
        {
          scriptRunId: "frag_1",
          fragmentIds: ["fragA"],
        }
      )

      const callsBeforePageTick = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(10000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsBeforePageTick)
      ).toHaveLength(1)
    })

    it("pauses ticks while a user st.dialog is open and resumes after dismissal, but not for app-chrome dialogs", async () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("navigation", NAVIGATION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      act(() => {
        getMockConnectionManagerProp("onMessage")(
          new ForwardMsg({
            delta: {
              type: "addBlock",
              addBlock: {
                dialog: {
                  title: "Confirm action",
                  dismissible: true,
                  isOpen: true,
                  width: 0,
                },
                allowEmpty: true,
              },
            },
            metadata: {
              deltaPath: [2, 0],
              activeScriptHash: "page_script_hash",
            },
          })
        )
      })
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      expect(screen.getByText("Confirm action")).toBeVisible()

      // While user dialog is open, ticks are skipped.
      act(() => {
        vi.advanceTimersByTime(6000)
      })
      expect(getPageAutoRerunCalls(connectionManager)).toHaveLength(0)

      // Dismiss the user dialog -> ticks resume on the next interval.
      const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
      await user.click(screen.getByLabelText("Close"))
      expect(screen.queryByText("Confirm action")).not.toBeInTheDocument()

      act(() => {
        vi.advanceTimersByTime(2000)
      })
      expect(getPageAutoRerunCalls(connectionManager)).toHaveLength(1)

      // Complete the resumed rerun so the timer re-arms before testing the chrome modal.
      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      // Open an app-chrome modal (Clear cache) -> ticks must NOT pause.
      await openCacheModal()
      const callsWithChromeModal = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(2000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsWithChromeModal)
      ).toHaveLength(1)
    })

    it("skips ticks while disconnected and resumes when reconnected", () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(false)

      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      act(() => {
        vi.advanceTimersByTime(4000)
      })
      expect(getPageAutoRerunCalls(connectionManager)).toHaveLength(0)

      // Reconnect -> next tick fires.
      getMockConnectionManager(true)
      act(() => {
        vi.advanceTimersByTime(2000)
      })
      expect(getPageAutoRerunCalls(connectionManager)).toHaveLength(1)
    })

    it("does not arm on compile errors, early rerun finishes, or stale finishes", () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      // Compile error
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "run_compile_err",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_WITH_COMPILE_ERROR,
        { scriptRunId: "run_compile_err", fragmentIds: [] }
      )

      // Early rerun finish
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "run_early",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN,
        { scriptRunId: "run_early", fragmentIds: [] }
      )

      // Stale finish from run_a arriving after run_b already started
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "run_a",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "run_b",
        fragmentIds: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "run_a",
          fragmentIds: [],
        }
      )

      act(() => {
        vi.advanceTimersByTime(10000)
      })
      expect(getPageAutoRerunCalls(connectionManager)).toHaveLength(0)
    })

    it("clamps very large intervals to the 32-bit setInterval maximum and cleans up on unmount", () => {
      const setIntervalSpy = vi.spyOn(global, "setInterval")
      const clearIntervalSpy = vi.spyOn(global, "clearInterval")
      const { unmount } = renderApp(getProps())
      getMockConnectionManager(true)

      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("pageConfigChanged", { runEvery: 30 * 24 * 60 * 60 })
      sendScriptFinished(ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY)

      expect(setIntervalSpy).toHaveBeenCalledWith(
        expect.any(Function),
        2_147_483_647
      )

      const clearsBeforeUnmount = clearIntervalSpy.mock.calls.length
      unmount()
      expect(clearIntervalSpy.mock.calls.length).toBeGreaterThan(
        clearsBeforeUnmount
      )
    })

    it("clears the page timer immediately on multipage navigation and ignores in-flight finishes", async () => {
      renderApp(getProps())
      const connectionManager = getMockConnectionManager(true)

      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "page_a_run",
        fragmentIds: [],
      })
      sendForwardMessage("navigation", {
        appPages: [
          {
            pageScriptHash: "page_a_hash",
            pageName: "Page A",
            urlPathname: "page_a",
            isDefault: true,
          },
          {
            pageScriptHash: "page_b_hash",
            pageName: "Page B",
            urlPathname: "page_b",
          },
        ],
        pageScriptHash: "page_a_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "page_a_run",
          fragmentIds: [],
        }
      )

      const navLinks = screen.getAllByTestId("stSidebarNavLink")
      expect(navLinks).toHaveLength(2)

      // Sidebar nav links can have pointer-events: none in this test context.
      const user = userEvent.setup({
        pointerEventsCheck: PointerEventsCheckLevel.Never,
        advanceTimers: advanceUserEventTimers,
      })
      await user.click(navLinks[1])

      // Late in-flight messages from Page A before Page B's NewSession must not re-arm.
      sendForwardMessage("pageConfigChanged", { runEvery: 2 })
      sendScriptFinished(
        ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY,
        {
          scriptRunId: "page_a_run",
          fragmentIds: [],
        }
      )

      const callsAfterNav = getSendMessageCount(connectionManager)
      act(() => {
        vi.advanceTimersByTime(6000)
      })
      expect(
        getPageAutoRerunCalls(connectionManager, callsAfterNav)
      ).toHaveLength(0)
    })
  })

  describe("App.requestFileURLs", () => {
    it("properly constructs fileUrlsRequest BackMsg", () => {
      renderApp(getProps())

      const sessionInfo = getStoredValue<SessionInfo>(SessionInfo)
      sessionInfo.setCurrent(mockSessionInfoProps())

      const connectionManager = getMockConnectionManager(true)

      const fileUploadClient =
        getStoredValue<FileUploadClient>(FileUploadClient)

      // @ts-expect-error - requestFileURLs is private
      fileUploadClient.requestFileURLs("myRequestId", [
        new File([""], "file1.txt"),
        new File([""], "file2.txt"),
        new File([""], "file3.txt"),
      ])

      // It's called twice
      // Once for the initial script run
      // Once for the file upload
      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].toJSON()
      ).toStrictEqual({
        fileUrlsRequest: {
          fileNames: ["file1.txt", "file2.txt", "file3.txt"],
          requestId: "myRequestId",
          sessionId: "mockSessionId",
        },
      })
    })

    it("rejects with error when server is disconnected", () => {
      // When disconnected, file upload requests should be rejected immediately
      // with an error. We can't queue and retry because reconnection triggers
      // a script rerun, which remounts the FileUploader component and
      // invalidates the promise callback.
      renderApp(getProps())

      const fileUploadClient =
        getStoredValue<FileUploadClient>(FileUploadClient)

      const onFileURLsResponseSpy = vi.spyOn(
        fileUploadClient,
        "onFileURLsResponse"
      )

      // @ts-expect-error - requestFileURLs is private
      fileUploadClient.requestFileURLs("myRequestId", [
        new File([""], "file1.txt"),
        new File([""], "file2.txt"),
        new File([""], "file3.txt"),
      ])

      const connectionManager = getMockConnectionManager()

      // No message sent when disconnected
      expect(connectionManager.sendMessage).not.toHaveBeenCalled()

      // Error response should be sent to reject the pending promise
      expect(onFileURLsResponseSpy).toHaveBeenCalledWith({
        responseId: "myRequestId",
        errorMsg:
          "Connection lost. Please wait for the app to reconnect, then try again.",
      })
    })

    it("resolves fetched file URLs from the fileUrlsResponse ForwardMsg", async () => {
      renderApp(getProps())
      const sessionInfo = getStoredValue<SessionInfo>(SessionInfo)
      sessionInfo.setCurrent(mockSessionInfoProps())
      const connectionManager = getMockConnectionManager(true)
      const fileUploadClient =
        getStoredValue<FileUploadClient>(FileUploadClient)

      const fileUrlsPromise = fileUploadClient.fetchFileURLs([
        new File([""], "file1.txt"),
      ])

      const requestId =
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].fileUrlsRequest
          .requestId
      const fileUrls = [
        {
          fileId: "file1",
          uploadUrl: "/upload/file1",
          deleteUrl: "/delete/file1",
        },
      ]
      sendForwardMessage("fileUrlsResponse", {
        responseId: requestId,
        fileUrls,
      })

      await expect(fileUrlsPromise).resolves.toEqual([
        expect.objectContaining(fileUrls[0]),
      ])
    })
  })

  describe("Test Main Menu shortcut functionality", () => {
    it("Tests dev menu shortcuts cannot be accessed as a viewer", async () => {
      const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
      renderApp(getProps())

      getMockConnectionManager(true)

      await user.keyboard("c")

      expect(
        screen.queryByText(
          "Are you sure you want to clear the app's function caches?"
        )
      ).not.toBeInTheDocument()
    })

    it("Tests dev menu shortcuts can be accessed as a developer", async () => {
      vi.useFakeTimers()

      try {
        renderApp(getProps())

        sendNewSession({
          ...NEW_SESSION_JSON,
          config: {
            ...NEW_SESSION_JSON.config,
            toolbarMode: Config.ToolbarMode.DEVELOPER,
          },
        })

        getMockConnectionManager(true)

        await expect(openCacheModal()).resolves.toBeUndefined()
      } finally {
        vi.useRealTimers()
      }
    })

    it("does not clear caches when the copy modifier is released first", async () => {
      const user = userEvent.setup({
        advanceTimers: advanceUserEventTimers,
      })
      renderApp(getProps())

      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.DEVELOPER,
        },
      })

      getMockConnectionManager(true)

      // Hold Cmd+C, then release Cmd before C.
      await user.keyboard("[MetaLeft>][KeyC>][/MetaLeft][/KeyC]")

      expect(
        screen.queryByTestId("stClearCacheDialog")
      ).not.toBeInTheDocument()
    })

    it("does not offer to clear caches while disconnected", async () => {
      const user = userEvent.setup()
      const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})
      try {
        renderApp(getProps())
        sendNewSession({
          ...NEW_SESSION_JSON,
          config: {
            ...NEW_SESSION_JSON.config,
            toolbarMode: Config.ToolbarMode.DEVELOPER,
          },
        })
        const connectionManager = getMockConnectionManager(false)

        await user.keyboard("c")

        expect(logErrorSpy).toHaveBeenCalledWith(
          "Cannot clear cache: disconnected from server"
        )
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
        expect(connectionManager.sendMessage).not.toHaveBeenCalled()
      } finally {
        logErrorSpy.mockRestore()
      }
    })

    it.each([
      {
        allowRunOnSave: true,
        expectedMessages: ["setRunOnSave", "rerunScript"],
      },
      { allowRunOnSave: false, expectedMessages: [] },
    ])(
      "sends $expectedMessages for the 'a' shortcut after a file change when allowRunOnSave=$allowRunOnSave",
      async ({ allowRunOnSave, expectedMessages }) => {
        const user = userEvent.setup()
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(true)
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })
        sendNewSession({
          ...NEW_SESSION_JSON,
          config: { ...NEW_SESSION_JSON.config, allowRunOnSave },
        })
        sendForwardMessage("sessionStatusChanged", {
          runOnSave: false,
          scriptIsRunning: false,
        })
        sendForwardMessage("sessionEvent", { type: "scriptChangedOnDisk" })
        expect(screen.getByRole("button", { name: "Rerun" })).toBeVisible()
        vi.mocked(connectionManager.sendMessage).mockClear()

        await user.keyboard("a")

        // Run-on-save must be updated first, because the server does not process
        // further messages until the rerun completes.
        expect(
          vi
            .mocked(connectionManager.sendMessage)
            .mock.calls.map(([message]) => message.type)
        ).toEqual(expectedMessages)
      }
    )

    it("starts a recording named after the script from the main menu", async () => {
      const user = userEvent.setup()
      const isSupportedSpy = vi
        .spyOn(ScreenCastRecorder, "isSupportedBrowser")
        .mockReturnValue(true)
      try {
        const props = getProps()
        renderApp(props)
        sendNewSession({ ...NEW_SESSION_JSON, name: "my_script" })
        await openMenu()
        expect(props.screenCast.startRecording).not.toHaveBeenCalled()

        await user.click(
          screen.getByRole("menuitem", { name: "Record screen" })
        )

        expect(
          props.screenCast.startRecording
        ).toHaveBeenCalledExactlyOnceWith(
          expect.stringMatching(
            /^streamlit-my_script-\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}$/
          )
        )
      } finally {
        isSupportedSpy.mockRestore()
      }
    })

    describe("Print", () => {
      let prevWindowParent: Window
      let printSpy: MockInstance<typeof window.print>

      beforeEach(() => {
        prevWindowParent = window.parent
        printSpy = vi.spyOn(window, "print").mockImplementation(() => {})
      })

      afterEach(() => {
        window.parent = prevWindowParent
        Reflect.deleteProperty(window, "iFrameResizer")
        printSpy.mockRestore()
      })

      const clickPrint = async (): Promise<void> => {
        const user = userEvent.setup()
        sendNewSession(NEW_SESSION_JSON)
        // Printing waits until the script is not running.
        sendForwardMessage("sessionStatusChanged", {
          runOnSave: false,
          scriptIsRunning: false,
        })
        await openMenu()
        await user.click(screen.getByRole("menuitem", { name: "Print" }))
      }

      it("prints the iframe that contains the app", async () => {
        const parentDocument = document.implementation.createHTMLDocument()
        // @ts-expect-error - parent is typed as Window, not a partial
        window.parent = { postMessage: vi.fn(), document: parentDocument }
        renderApp(getProps())

        const embeddingClass = Array.from(
          screen.getByTestId("stApp").classList
        ).find(name => name.startsWith("stAppEmbeddingId-"))
        const frameDocument = document.implementation.createHTMLDocument()
        frameDocument.body.innerHTML = `<div class="${embeddingClass}"></div>`
        const framePrint = vi.fn()
        const frameWindow: Record<string, unknown> = {
          document: frameDocument,
          print: framePrint,
        }
        frameWindow.window = frameWindow
        const appFrame = parentDocument.createElement("iframe")
        // jsdom leaves contentWindow null for iframes in detached documents.
        Object.defineProperty(appFrame, "contentDocument", {
          value: frameDocument,
          configurable: true,
        })
        Object.defineProperty(appFrame, "contentWindow", {
          value: frameWindow,
          configurable: true,
        })
        parentDocument.body.appendChild(appFrame)

        await clickPrint()

        expect(framePrint).toHaveBeenCalledTimes(1)
        expect(printSpy).not.toHaveBeenCalled()
      })

      it("prints its own window when the embedding page is cross-origin", async () => {
        const readParentDocument = vi.fn(() => {
          throw new DOMException("Blocked a frame", "SecurityError")
        })
        // @ts-expect-error - parent is typed as Window, not a partial
        window.parent = {
          postMessage: vi.fn(),
          get document() {
            return readParentDocument()
          },
        }
        renderApp(getProps())

        await clickPrint()

        expect(readParentDocument).toHaveBeenCalled()
        expect(printSpy).toHaveBeenCalledTimes(1)
      })
    })

    it("stops screencast recording when Escape is released", async () => {
      const user = userEvent.setup()
      const props = getProps()
      renderApp(props)

      await user.keyboard("{Escape}")

      expect(props.screenCast.stopRecording).toHaveBeenCalled()
    })

    it("sends setRunOnSave to the server when Auto rerun is toggled", async () => {
      const user = userEvent.setup()
      renderApp(getProps())
      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          allowRunOnSave: true,
          toolbarMode: Config.ToolbarMode.DEVELOPER,
        },
      })
      const connectionManager = getMockConnectionManager(true)
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      // @ts-expect-error - sendMessage is not typed as a vitest mock
      connectionManager.sendMessage.mockClear()

      await openMenu()
      const toggle = screen.getByRole("menuitemcheckbox", {
        name: /Auto rerun/,
      })
      expect(toggle).toHaveAttribute("aria-checked", "false")

      await user.click(toggle)

      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].toJSON()
      ).toStrictEqual({ setRunOnSave: true })
      expect(
        screen.getByRole("menuitemcheckbox", { name: /Auto rerun/ })
      ).toHaveAttribute("aria-checked", "true")
    })
  })

  describe("showDevelopmentMenu", () => {
    let prevWindowLocation: Location

    beforeEach(() => {
      prevWindowLocation = window.location
    })

    afterEach(() => {
      Object.defineProperty(window, "location", {
        value: prevWindowLocation,
        writable: true,
        configurable: true,
      })
    })

    it.each([
      // # Test cases for toolbarMode = Config.ToolbarMode.AUTO
      // Show developer menu only for localhost.
      ["localhost", false, Config.ToolbarMode.AUTO, true],
      ["127.0.0.1", false, Config.ToolbarMode.AUTO, true],
      ["remoteHost", false, Config.ToolbarMode.AUTO, false],
      // Show developer menu only for all host when hostIsOwner == true.
      ["localhost", true, Config.ToolbarMode.AUTO, true],
      ["127.0.0.1", true, Config.ToolbarMode.AUTO, true],
      ["remoteHost", true, Config.ToolbarMode.AUTO, true],
      // # Test cases for toolbarMode = Config.ToolbarMode.DEVELOPER
      // Show developer menu always regardless of other parameters
      ["localhost", false, Config.ToolbarMode.DEVELOPER, true],
      ["127.0.0.1", false, Config.ToolbarMode.DEVELOPER, true],
      ["remoteHost", false, Config.ToolbarMode.DEVELOPER, true],
      ["localhost", true, Config.ToolbarMode.DEVELOPER, true],
      ["127.0.0.1", true, Config.ToolbarMode.DEVELOPER, true],
      ["remoteHost", true, Config.ToolbarMode.DEVELOPER, true],
      // # Test cases for toolbarMode = Config.ToolbarMode.VIEWER
      // Hide developer menu always regardless of other parameters
      ["localhost", false, Config.ToolbarMode.VIEWER, false],
      ["127.0.0.1", false, Config.ToolbarMode.VIEWER, false],
      ["remoteHost", false, Config.ToolbarMode.VIEWER, false],
      ["localhost", true, Config.ToolbarMode.VIEWER, false],
      ["127.0.0.1", true, Config.ToolbarMode.VIEWER, false],
      ["remoteHost", true, Config.ToolbarMode.VIEWER, false],
    ])(
      "should render or not render dev menu depending on hostname, host ownership, toolbarMode[%s, %s, %s]",
      (hostname, hostIsOwnr, toolbarMode, expectedResult) => {
        mockWindowLocation(hostname)

        const result = showDevelopmentOptions(hostIsOwnr, toolbarMode)

        expect(result).toEqual(expectedResult)
      }
    )
  })

  describe("App.handleConnectionStateChanged", () => {
    beforeEach(() => {
      // Clean all mocks
      vi.clearAllMocks()
    })

    it("sends WEBSOCKET_CONNECTED and WEBSOCKET_DISCONNECTED messages", () => {
      renderApp(getProps())

      const connectionManager = getMockConnectionManager(false)
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      act(() =>
        // @ts-expect-error - connectionManager.props is private
        connectionManager.props.connectionStateChanged(
          ConnectionState.CONNECTED
        )
      )
      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "WEBSOCKET_CONNECTED",
      })

      // Change the ConnectionManager state to anything other than
      // ConnectionState.CONNECTED. Moving from CONNECTED to any other state
      // should cause us to send a WEBSOCKET_DISCONNECTED message.
      act(() =>
        // @ts-expect-error - connectionManager.props is private
        connectionManager.props.connectionStateChanged(
          ConnectionState.PINGING_SERVER
        )
      )
      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "WEBSOCKET_DISCONNECTED",
        attemptingToReconnect: true,
      })
    })

    it("offers the previous session id for reconnecting only after a disconnect", () => {
      renderApp(getProps())
      const getLastSessionId = getMockConnectionManagerProp("getLastSessionId")
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      sendNewSession(NEW_SESSION_JSON)
      expect(getLastSessionId()).toBeUndefined()

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.PINGING_SERVER
        )
      })

      expect(getLastSessionId()).toBe("sessionId")
    })

    it("correctly sets the data-test-connection-state attribute", () => {
      renderApp(getProps())

      const connectionManager = getMockConnectionManager(false)

      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-connection-state",
        ConnectionState.INITIAL
      )

      act(() =>
        // @ts-expect-error - connectionManager.props is private
        connectionManager.props.connectionStateChanged(
          ConnectionState.CONNECTED
        )
      )
      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-connection-state",
        ConnectionState.CONNECTED
      )

      act(() =>
        // @ts-expect-error - connectionManager.props is private
        connectionManager.props.connectionStateChanged(
          ConnectionState.PINGING_SERVER
        )
      )
      expect(screen.getByTestId("stApp")).toHaveAttribute(
        "data-test-connection-state",
        ConnectionState.PINGING_SERVER
      )
    })

    it("sets attemptingToReconnect to false if DISCONNECTED_FOREVER", () => {
      renderApp(getProps())

      const connectionManager = getMockConnectionManager(false)
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      act(() =>
        // @ts-expect-error - connectionManager.props is private
        connectionManager.props.connectionStateChanged(
          ConnectionState.CONNECTED
        )
      )
      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "WEBSOCKET_CONNECTED",
      })

      act(() =>
        // @ts-expect-error - connectionManager.props is private
        connectionManager.props.connectionStateChanged(
          ConnectionState.DISCONNECTED_FOREVER
        )
      )
      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "WEBSOCKET_DISCONNECTED",
        attemptingToReconnect: false,
      })
    })

    it("requests script rerun if this is the first time we've connected", () => {
      renderApp(getProps())
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)
      const sendUpdateWidgetsMessageSpy = vi.spyOn(
        widgetStateManager,
        "sendUpdateWidgetsMessage"
      )

      sendNewSession(NEW_SESSION_JSON)

      // Confirm previous session info does not exist
      const sessionInfo = getStoredValue<SessionInfo>(SessionInfo)
      expect(sessionInfo.last).toBeFalsy()

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      expect(sendUpdateWidgetsMessageSpy).toHaveBeenCalled()
    })

    it("requests script rerun if script run was interrupted", () => {
      renderApp(getProps())
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      sendNewSession(NEW_SESSION_JSON)

      // trigger a state transition to RUNNING
      getMockConnectionManager(true)
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.DISCONNECTED_FOREVER
        )
      })

      // Ensure sessionInfo.last exists so check based on lastRunWasInterrupted
      const sessionInfo = getStoredValue<SessionInfo>(SessionInfo)
      sessionInfo.setCurrent(mockSessionInfoProps())
      sessionInfo.setCurrent(mockSessionInfoProps())
      expect(sessionInfo.last).toBeTruthy()

      // Initialize spy here to verify triggered from handleConnectionStateChanged
      const sendUpdateWidgetsMessageSpy = vi.spyOn(
        widgetStateManager,
        "sendUpdateWidgetsMessage"
      )

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      expect(sendUpdateWidgetsMessageSpy).toHaveBeenCalled()
    })

    it("requests script rerun if wasRerunRequested is true", async () => {
      const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
      renderApp(getProps())
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      sendNewSession(NEW_SESSION_JSON)

      // trigger a state transition to RERUN_REQUESTED
      getMockConnectionManager(true)
      await user.keyboard("r")

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.DISCONNECTED_FOREVER
        )
      })

      // Ensure sessionInfo.last exists
      const sessionInfo = getStoredValue<SessionInfo>(SessionInfo)
      sessionInfo.setCurrent(mockSessionInfoProps())
      sessionInfo.setCurrent(mockSessionInfoProps())
      expect(sessionInfo.last).toBeTruthy()

      // Initialize spy here to verify triggered from handleConnectionStateChanged
      const sendUpdateWidgetsMessageSpy = vi.spyOn(
        widgetStateManager,
        "sendUpdateWidgetsMessage"
      )

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      expect(sendUpdateWidgetsMessageSpy).toHaveBeenCalled()
    })

    it("does not request script rerun by default for subsequent run", () => {
      renderApp(getProps())
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: false,
      })

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.DISCONNECTED_FOREVER
        )
      })
      // Initialize spy here to verify triggered from handleConnectionStateChanged
      const sendUpdateWidgetsMessageSpy = vi.spyOn(
        widgetStateManager,
        "sendUpdateWidgetsMessage"
      )
      // Somehow the spy still registers one previous call to the function.
      // To work around this, we clear the spy
      sendUpdateWidgetsMessageSpy.mockClear()

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      expect(sendUpdateWidgetsMessageSpy).not.toHaveBeenCalled()
    })

    it("requests script rerun if fragmentIdsThisRun is not empty", () => {
      renderApp(getProps())
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      sendNewSession(NEW_SESSION_JSON, {
        scriptRunId: "script_run_id",
        fragmentIds: ["myFragmentId"],
      })

      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: false,
      })

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.DISCONNECTED_FOREVER
        )
      })

      // Ensure sessionInfo.last exists so check based on lastRunWasInterrupted
      const sessionInfo = getStoredValue<SessionInfo>(SessionInfo)
      sessionInfo.setCurrent(mockSessionInfoProps())
      sessionInfo.setCurrent(mockSessionInfoProps())
      expect(sessionInfo.last).toBeTruthy()

      // Initialize spy here to verify triggered from handleConnectionStateChanged
      const sendUpdateWidgetsMessageSpy = vi.spyOn(
        widgetStateManager,
        "sendUpdateWidgetsMessage"
      )
      sendUpdateWidgetsMessageSpy.mockClear()

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      expect(sendUpdateWidgetsMessageSpy).toHaveBeenCalled()
    })

    it("requests script rerun if autoReruns is not empty", () => {
      vi.useFakeTimers()
      renderApp(getProps())
      const widgetStateManager =
        getStoredValue<WidgetStateManager>(WidgetStateManager)

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("autoRerun", {
        interval: 1,
        fragmentId: "myFragmentId",
      })

      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: false,
      })

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.DISCONNECTED_FOREVER
        )
      })

      // Ensure sessionInfo.last exists so check based on lastRunWasInterrupted
      const sessionInfo = getStoredValue<SessionInfo>(SessionInfo)
      sessionInfo.setCurrent(mockSessionInfoProps())
      sessionInfo.setCurrent(mockSessionInfoProps())
      expect(sessionInfo.last).toBeTruthy()

      // Initialize spy here to verify triggered from handleConnectionStateChanged
      const sendUpdateWidgetsMessageSpy = vi.spyOn(
        widgetStateManager,
        "sendUpdateWidgetsMessage"
      )
      sendUpdateWidgetsMessageSpy.mockClear()

      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })
      expect(sendUpdateWidgetsMessageSpy).toHaveBeenCalled()
      vi.useRealTimers()
    })
  })

  describe("handles HostCommunication messaging", () => {
    function prepareHostCommunicationManager(
      options = {},
      props = getProps()
    ): HostCommunicationManager {
      renderApp(props)

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      act(() => {
        getMockConnectionManagerProp("onHostConfigResp")({
          allowedOrigins: ["https://devel.streamlit.test"],
          useExternalAuthToken: false,
          disableFullscreenMode: false,
          enableCustomParentMessages: false,
          mapboxToken: "",
          metricsUrl: "test.streamlit.io",
          blockErrorDialogs: false,
          ...options,
        })
      })

      return hostCommunicationMgr
    }

    /** Distributive Omit that works correctly over union types. */
    type DistributiveOmit<T, K extends keyof T> = T extends unknown
      ? Omit<T, K>
      : never

    function fireWindowPostMessage(
      message: DistributiveOmit<IHostToGuestMessage, "stCommVersion">
    ): void {
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      // The manager registers `receiveHostMessage` as the window "message"
      // listener and now only accepts trusted events originating from the
      // direct parent frame. jsdom marks synthetically dispatched events as
      // untrusted and does not allow overriding `isTrusted`, so we invoke the
      // handler directly with an event that mimics a genuine host message
      // (trusted and sourced from the parent frame).
      act(() => {
        hostCommunicationMgr.receiveHostMessage({
          isTrusted: true,
          source: window.parent,
          origin: "https://devel.streamlit.test",
          data: {
            stCommVersion: HOST_COMM_VERSION,
            ...message,
          },
        } as unknown as MessageEvent)
      })
    }

    it("sends SCRIPT_RUN_STATE_CHANGED signal to the host when the app is first rendered", () => {
      const hostCommunicationMgr = prepareHostCommunicationManager()

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SCRIPT_RUN_STATE_CHANGED",
        scriptRunState: ScriptRunState.NOT_RUNNING,
      })
    })

    it("sends theme info to the host when the app is first rendered", () => {
      const hostCommunicationMgr = prepareHostCommunicationManager()

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SET_THEME_CONFIG",
        themeInfo: toExportedTheme(lightTheme.emotion),
      })
    })

    it("closes modals when the modal closure message has been received", async () => {
      vi.useFakeTimers()
      prepareHostCommunicationManager()

      try {
        // We display the clear cache dialog as an example
        sendNewSession({
          ...NEW_SESSION_JSON,
          config: {
            ...NEW_SESSION_JSON.config,
            toolbarMode: Config.ToolbarMode.DEVELOPER,
          },
        })

        getMockConnectionManager(true)

        await openCacheModal()

        fireWindowPostMessage({
          type: "CLOSE_MODAL",
        })

        expect(
          screen.queryByText(
            "Are you sure you want to clear the app's function caches?"
          )
        ).not.toBeInTheDocument()
      } finally {
        vi.useRealTimers()
      }
    })

    it("does not prevent a modal from opening when closure message is set", async () => {
      vi.useFakeTimers()
      prepareHostCommunicationManager()

      try {
        // We display the clear cache dialog as an example
        sendNewSession({
          ...NEW_SESSION_JSON,
          config: {
            ...NEW_SESSION_JSON.config,
            toolbarMode: Config.ToolbarMode.DEVELOPER,
          },
        })

        getMockConnectionManager(true)

        await openCacheModal()

        fireWindowPostMessage({
          type: "CLOSE_MODAL",
        })

        expect(
          screen.queryByText(
            "Are you sure you want to clear the app's function caches?"
          )
        ).not.toBeInTheDocument()

        await openCacheModal()
      } finally {
        vi.useRealTimers()
      }
    })

    it("changes scriptRunState and triggers stopScript when STOP_SCRIPT message has been received", () => {
      // Since we mock the isEmbed function, we need to set its return value
      vi.mocked(isEmbed).mockReturnValue(false)
      const hostCommunicationMgr = prepareHostCommunicationManager()
      const connectionManager = getMockConnectionManager(true)

      // Mark the script as running
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })

      fireWindowPostMessage({
        type: "STOP_SCRIPT",
      })

      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].toJSON()
      ).toStrictEqual({
        stopScript: true,
      })
      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SCRIPT_RUN_STATE_CHANGED",
        scriptRunState: ScriptRunState.STOP_REQUESTED,
      })
    })

    it("changes scriptRunState and triggers rerunScript when scriptRerunRequested message has been received", () => {
      const hostCommunicationMgr = prepareHostCommunicationManager()

      const connectionManager = getMockConnectionManager(true)

      fireWindowPostMessage({
        type: "RERUN_SCRIPT",
      })

      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].toJSON()
      ).toStrictEqual({
        rerunScript: {
          pageName: "",
          pageScriptHash: "",
          queryString: "",
          widgetStates: {},
          rerunRequestId: 1,
          contextInfo: {
            locale: "en-US",
            isEmbedded: false,
            timezone: "UTC",
            timezoneOffset: 0,
            url: "http://localhost:3000/",
            colorScheme: "light",
          },
        },
      })

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SCRIPT_RUN_STATE_CHANGED",
        scriptRunState: ScriptRunState.RERUN_REQUESTED,
      })
    })

    it("fires clearCache BackMsg when CLEAR_CACHE window message has been received", () => {
      prepareHostCommunicationManager()

      const connectionManager = getMockConnectionManager(true)

      fireWindowPostMessage({
        type: "CLEAR_CACHE",
      })

      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].toJSON()
      ).toStrictEqual({
        clearCache: true,
      })
    })

    it("calls window.print when PRINT_APP window message has been received", () => {
      const printSpy = vi.spyOn(window, "print").mockImplementation(() => {})
      try {
        prepareHostCommunicationManager()

        fireWindowPostMessage({
          type: "PRINT_APP",
        })

        expect(printSpy).toHaveBeenCalledTimes(1)
      } finally {
        printSpy.mockRestore()
      }
    })

    it("waits for the script to finish running before printing on PRINT_APP", () => {
      vi.useFakeTimers()
      const printSpy = vi.spyOn(window, "print").mockImplementation(() => {})
      try {
        prepareHostCommunicationManager()
        sendForwardMessage("sessionStatusChanged", {
          runOnSave: false,
          scriptIsRunning: true,
        })

        fireWindowPostMessage({ type: "PRINT_APP" })
        act(() => {
          vi.advanceTimersByTime(500)
        })
        expect(printSpy).not.toHaveBeenCalled()

        sendForwardMessage("sessionStatusChanged", {
          runOnSave: false,
          scriptIsRunning: false,
        })
        act(() => {
          vi.advanceTimersByTime(500)
        })
        expect(printSpy).toHaveBeenCalledTimes(1)
      } finally {
        printSpy.mockRestore()
        vi.useRealTimers()
      }
    })

    it.each([
      ["Light", lightTheme.name],
      ["Dark", darkTheme.name],
    ] as const)(
      "switches to the %s preset theme on SET_CUSTOM_THEME_CONFIG",
      (themeName, expectedName) => {
        const props = getProps()
        prepareHostCommunicationManager({}, props)

        fireWindowPostMessage({ type: "SET_CUSTOM_THEME_CONFIG", themeName })

        expect(props.theme.setTheme).toHaveBeenCalledWith(
          expect.objectContaining({ name: expectedName })
        )
        expect(props.theme.setImportedTheme).not.toHaveBeenCalled()
      }
    )

    it("imports the host theme on SET_CUSTOM_THEME_CONFIG with themeInfo", () => {
      const props = getProps()
      prepareHostCommunicationManager({}, props)
      const themeInfo = { primaryColor: "#ff00ff" }

      fireWindowPostMessage({ type: "SET_CUSTOM_THEME_CONFIG", themeInfo })

      expect(props.theme.setImportedTheme).toHaveBeenCalledWith(themeInfo)
      expect(props.theme.setTheme).not.toHaveBeenCalled()
    })

    it("passes the host file upload config to the endpoints", () => {
      prepareHostCommunicationManager()
      const endpoints = getStoredValue<ReturnType<typeof mockEndpoints>>(
        DefaultStreamlitEndpoints
      )
      endpoints.setFileUploadClientConfig = vi.fn()
      const fileUploadConfig = {
        prefix: "https://uploads.streamlit.test/",
        headers: { "X-Upload-Token": "token" },
      }

      fireWindowPostMessage({
        type: "SET_FILE_UPLOAD_CLIENT_CONFIG",
        ...fileUploadConfig,
      })

      expect(endpoints.setFileUploadClientConfig).toHaveBeenCalledWith(
        fileUploadConfig
      )
    })

    it("uses the host page link base URL when building sidebar nav links", () => {
      prepareHostCommunicationManager()
      const endpoints = getStoredValue<ReturnType<typeof mockEndpoints>>(
        DefaultStreamlitEndpoints
      )
      sendNewSession({ ...NEW_SESSION_JSON, appPages: [] })
      sendForwardMessage("navigation", {
        ...NAVIGATION_JSON,
        appPages: [
          ...(NAVIGATION_JSON.appPages ?? []),
          { pageScriptHash: "hash2", pageName: "page2", urlPathname: "page2" },
        ],
      })
      vi.mocked(endpoints.buildAppPageURL).mockClear()

      fireWindowPostMessage({
        type: "SET_PAGE_LINK_BASE_URL",
        pageLinkBaseUrl: "https://share.streamlit.test/app",
      })

      expect(endpoints.buildAppPageURL).toHaveBeenCalledWith(
        "https://share.streamlit.test/app",
        expect.objectContaining({ pageName: "page2" })
      )
    })

    it("shows developer menu items once the host reports the user is an owner", async () => {
      const prevWindowLocation = window.location
      try {
        mockWindowLocation("remoteHost")
        prepareHostCommunicationManager()
        sendNewSession(NEW_SESSION_JSON)

        await openMenu()
        expect(getMenuLabels()).not.toContain("Rerun")

        fireWindowPostMessage({ type: "SET_IS_OWNER", isOwner: true })

        expect(getMenuLabels()).toContain("Rerun")
      } finally {
        Object.defineProperty(window, "location", {
          value: prevWindowLocation,
          writable: true,
          configurable: true,
        })
      }
    })

    it.each([
      ["RERUN_SCRIPT", "Cannot rerun script when disconnected from server."],
      ["STOP_SCRIPT", "Cannot stop app when disconnected from server."],
      ["CLEAR_CACHE", "Cannot clear cache: disconnected from server"],
      [
        "SEND_APP_HEARTBEAT",
        "Cannot send app heartbeat: disconnected from server",
      ],
    ] as const)(
      "does not send a BackMsg for %s while disconnected",
      (type, expectedError) => {
        const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})
        try {
          prepareHostCommunicationManager()
          const connectionManager = getMockConnectionManager(false)

          fireWindowPostMessage({ type })

          expect(connectionManager.sendMessage).not.toHaveBeenCalled()
          expect(logErrorSpy).toHaveBeenCalledWith(expectedError)
        } finally {
          logErrorSpy.mockRestore()
        }
      }
    )

    it("ignores STOP_SCRIPT when the script is not running", () => {
      const hostCommunicationMgr = prepareHostCommunicationManager()
      const connectionManager = getMockConnectionManager(true)

      fireWindowPostMessage({ type: "STOP_SCRIPT" })

      expect(connectionManager.sendMessage).not.toHaveBeenCalled()
      expect(hostCommunicationMgr.sendMessageToHost).not.toHaveBeenCalledWith({
        type: "SCRIPT_RUN_STATE_CHANGED",
        scriptRunState: ScriptRunState.STOP_REQUESTED,
      })
    })

    it("forwards websocket client errors to the host", () => {
      const hostCommunicationMgr = prepareHostCommunicationManager()

      getMockConnectionManagerProp("sendClientError")(
        403,
        "Forbidden",
        "https://devel.streamlit.test/_stcore/health"
      )

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "CLIENT_ERROR",
        component: "Websocket Connection",
        error: 403,
        message: "Forbidden",
        source: "https://devel.streamlit.test/_stcore/health",
      })
    })

    it("forwards endpoint client errors to the host", () => {
      const hostCommunicationMgr = prepareHostCommunicationManager()
      const endpointsProps = vi
        .mocked(DefaultStreamlitEndpoints)
        .mock.calls.at(-1)?.[0]

      expect(endpointsProps).toBeDefined()
      endpointsProps?.sendClientError(
        "Custom Component",
        404,
        "Not Found",
        "https://devel.streamlit.test/component/index.html",
        "my_component"
      )

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "CLIENT_ERROR",
        component: "Custom Component",
        error: 404,
        message: "Not Found",
        source: "https://devel.streamlit.test/component/index.html",
        customComponentName: "my_component",
      })
    })

    it("fires appHeartbeat BackMsg when SEND_APP_HEARTBEAT window message has been received", () => {
      prepareHostCommunicationManager()

      const connectionManager = getMockConnectionManager(true)

      fireWindowPostMessage({
        type: "SEND_APP_HEARTBEAT",
      })

      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].toJSON()
      ).toStrictEqual({
        appHeartbeat: true,
      })
    })

    it("calls onHeartbeatSent with timeout when SEND_APP_HEARTBEAT has ackTimeoutMilliseconds", () => {
      prepareHostCommunicationManager()

      const connectionManager = getMockConnectionManager(true)

      fireWindowPostMessage({
        type: "SEND_APP_HEARTBEAT",
        ackTimeoutMilliseconds: 59000,
      })

      expect(connectionManager.onHeartbeatSent).toHaveBeenCalledTimes(1)
      expect(connectionManager.onHeartbeatSent).toHaveBeenCalledWith(59000)
      // Sending a heartbeat should not trigger the ack handler
      expect(connectionManager.onHeartbeatAckReceived).not.toHaveBeenCalled()
    })

    it("calls onHeartbeatSent(0) when SEND_APP_HEARTBEAT is received without ackTimeoutMilliseconds", () => {
      prepareHostCommunicationManager()

      const connectionManager = getMockConnectionManager(true)

      fireWindowPostMessage({
        type: "SEND_APP_HEARTBEAT",
      })

      expect(connectionManager.onHeartbeatSent).toHaveBeenCalledTimes(1)
      expect(connectionManager.onHeartbeatSent).toHaveBeenCalledWith(0)
      expect(connectionManager.onHeartbeatAckReceived).not.toHaveBeenCalled()
    })

    it("calls onHeartbeatAckReceived when heartbeatAck ForwardMsg is received", () => {
      prepareHostCommunicationManager()

      const connectionManager = getMockConnectionManager(true)

      act(() => {
        sendForwardMessage("heartbeatAck", true)
      })

      expect(connectionManager.onHeartbeatAckReceived).toHaveBeenCalledTimes(1)
      expect(connectionManager.onHeartbeatSent).not.toHaveBeenCalled()
    })

    it("disables widgets when SET_INPUTS_DISABLED is sent by host", async () => {
      renderApp(getProps())
      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })
      act(() => {
        sendForwardMessage(
          "delta",
          {
            type: "newElement",
            newElement: {
              type: "textInput",
              textInput: {
                label: "test input",
                type: TextInput.Type.DEFAULT,
                id: "test_input",
                disabled: false,
              },
            },
          },
          { deltaPath: [0, 0] }
        )
      })

      await waitFor(
        () => {
          expect(screen.getByLabelText("test input")).toBeInTheDocument()
        },
        {
          timeout: 10000,
        }
      )

      // widgets are initially disabled since the app is not CONNECTED
      expect(screen.getByLabelText("test input")).toHaveAttribute("disabled")

      act(() =>
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      )

      // widgets are enabled once CONNECTED
      expect(screen.getByLabelText("test input")).not.toHaveAttribute(
        "disabled"
      )

      // have the host disable widgets
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      hostCommunicationMgr.setAllowedOrigins({
        allowedOrigins: ["https://devel.streamlit.test"],
        useExternalAuthToken: false,
      })
      fireWindowPostMessage({
        type: "SET_INPUTS_DISABLED",
        disabled: true,
      })

      expect(screen.getByLabelText("test input")).toHaveAttribute("disabled")

      // have the host reenable widgets
      fireWindowPostMessage({
        type: "SET_INPUTS_DISABLED",
        disabled: false,
      })

      expect(screen.getByLabelText("test input")).not.toHaveAttribute(
        "disabled"
      )
    })

    it("sends SCRIPT_RUN_STATE_CHANGED signal to the host when scriptRunState changing", () => {
      // We test the scenarios of the following runstate changes
      //   1. Script is now running
      //   2. Script was running and stopped
      //   3. Script had a compilation error
      // The other solutions test the following:
      //   1. The script's initial state of not running
      //   2. A script rerun was requested
      //   3. A script stop was requested

      const hostCommunicationMgr = prepareHostCommunicationManager()

      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SCRIPT_RUN_STATE_CHANGED",
        scriptRunState: ScriptRunState.RUNNING,
      })

      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: false,
      })

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SCRIPT_RUN_STATE_CHANGED",
        scriptRunState: ScriptRunState.NOT_RUNNING,
      })

      sendForwardMessage("sessionEvent", {
        type: "scriptCompilationException",
      })

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SCRIPT_RUN_STATE_CHANGED",
        scriptRunState: ScriptRunState.COMPILATION_ERROR,
      })
    })

    it("does not sends SCRIPT_RUN_STATE_CHANGED signal to the host when scriptRunState changing to the same state", () => {
      const hostCommunicationMgr = prepareHostCommunicationManager()

      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "SCRIPT_RUN_STATE_CHANGED",
        scriptRunState: ScriptRunState.RUNNING,
      })

      // @ts-expect-error - sendMessageToHost is not typed as a vitest mock
      hostCommunicationMgr.sendMessageToHost.mockClear()

      // Send a status of script to is running again
      sendForwardMessage("sessionStatusChanged", {
        runOnSave: false,
        scriptIsRunning: true,
      })

      expect(hostCommunicationMgr.sendMessageToHost).not.toHaveBeenCalled()
    })

    it("responds to page change request messages", () => {
      // Since we mock the isEmbed function, we need to set its return value
      vi.mocked(isEmbed).mockReturnValue(false)
      prepareHostCommunicationManager()

      const connectionManager = getMockConnectionManager(true)

      fireWindowPostMessage({
        type: "REQUEST_PAGE_CHANGE",
        pageScriptHash: "hash1",
      })

      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].toJSON()
      ).toStrictEqual({
        rerunScript: {
          pageName: "",
          pageScriptHash: "hash1",
          queryString: "",
          widgetStates: {},
          rerunRequestId: 1,
          contextInfo: {
            locale: "en-US",
            isEmbedded: false,
            timezone: "UTC",
            timezoneOffset: 0,
            url: "http://localhost:3000/",
            colorScheme: "light",
          },
        },
      })
    })

    it("clears fragment auto rerun intervals when page changes", () => {
      prepareHostCommunicationManager()

      // autoRerun uses setInterval under-the-hood, so use fake timers
      vi.useFakeTimers()
      sendForwardMessage("autoRerun", {
        interval: 1, // in seconds
        fragmentId: "fragmentId",
      })

      // advance timer X times to trigger the interval-function
      const times = 3
      for (let i = 0; i < times; i++) {
        vi.advanceTimersByTime(1000) // in milliseconds
      }

      const connectionManager = getMockConnectionManager()
      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(times)
      // ensure that all calls came from the autoRerun by checking the fragment id
      for (let i = 0; i < times; i++) {
        expect(
          // @ts-expect-error - sendMessage is not typed as a vitest mock
          connectionManager.sendMessage.mock.calls[i][0].rerunScript
        ).toEqual(
          expect.objectContaining({
            isAutoRerun: true,
            fragmentId: "fragmentId",
          })
        )
      }

      // trigger a page change. we use a post message instead
      // of triggering a pange change via a newSession message,
      // because a new session also clears the autoRerun intervals
      fireWindowPostMessage({
        type: "REQUEST_PAGE_CHANGE",
        pageScriptHash: "hash1",
      })

      for (let i = 0; i < times; i++) {
        vi.advanceTimersByTime(1000) // in milliseconds
      }

      // make sure that no new messages were sent after switching the page
      // despite advancing the timer. We could check whether clearInterval
      // was called, but this check is more observing the behavior than checking
      // the exact internals.
      const oldCallCountPlusPageChangeRequest = times + 1
      expect(connectionManager.sendMessage).toHaveBeenCalledTimes(
        oldCallCountPlusPageChangeRequest
      )

      vi.useRealTimers()
    })

    describe("handleSetMenuItems", () => {
      let prevWindowLocation: Location

      beforeEach(() => {
        prevWindowLocation = window.location
      })

      afterEach(() => {
        Object.defineProperty(window, "location", {
          value: prevWindowLocation,
          writable: true,
          configurable: true,
        })
      })

      it("shows hostMenuItems", async () => {
        mockWindowLocation("https://devel.streamlit.test")
        renderApp(getProps())

        const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
          HostCommunicationManager
        )

        hostCommunicationMgr.setAllowedOrigins({
          allowedOrigins: ["https://devel.streamlit.test"],
          useExternalAuthToken: false,
        })

        sendNewSession({
          ...NEW_SESSION_JSON,
          config: {
            ...NEW_SESSION_JSON.config,
            toolbarMode: Config.ToolbarMode.DEVELOPER,
          },
        })

        await openMenu()

        // Verify initial menu items (dev mode: Rerun visible)
        let menuLabels = getMenuLabels()
        expect(menuLabels).toEqual(["Rerun", "Clear cache", "Print"])

        fireWindowPostMessage({
          type: "SET_MENU_ITEMS",
          items: [{ type: "text", label: "Fork this App", key: "fork" }],
        })

        // Verify host menu item was added in correct position
        menuLabels = getMenuLabels()
        expect(menuLabels).toEqual([
          "Rerun",
          "Clear cache",
          "Print",
          "Fork this App",
        ])
      })
    })

    it("shows hostToolbarItems", () => {
      prepareHostCommunicationManager()

      sendNewSession(NEW_SESSION_JSON)

      expect(
        screen.queryByTestId("stToolbarActionButton")
      ).not.toBeInTheDocument()

      fireWindowPostMessage({
        type: "SET_TOOLBAR_ITEMS",
        items: [
          {
            key: "favorite",
            icon: "star.svg",
          },
        ],
      })

      expect(screen.getByTestId("stToolbarActionButton")).toBeVisible()
    })

    it("sets hideSidebarNav based on the server config option and host setting", () => {
      prepareHostCommunicationManager()

      expect(screen.queryByTestId("stSidebarNav")).not.toBeInTheDocument()

      const appPages = [
        {
          pageScriptHash: "hash1",
          pageName: "page1",
          urlPathname: "page1",
          isDefault: true,
        },
        { pageScriptHash: "hash2", pageName: "page2", urlPathname: "page2" },
      ]

      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [],
        pageScriptHash: "hash1",
      })
      sendForwardMessage("navigation", {
        appPages,
        pageScriptHash: "hash1",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      expect(screen.getByTestId("stSidebarNav")).toBeInTheDocument()

      fireWindowPostMessage({
        type: "SET_SIDEBAR_NAV_VISIBILITY",
        hidden: true,
      })

      expect(screen.queryByTestId("stSidebarNav")).not.toBeInTheDocument()
    })

    it("shows toolbar in minimal mode when host menu items exist", () => {
      prepareHostCommunicationManager()

      // Set toolbar mode to minimal
      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.MINIMAL,
        },
      })

      // Initially no toolbar in minimal mode
      expect(screen.queryByTestId("stMainMenu")).not.toBeInTheDocument()

      // Add host menu items
      fireWindowPostMessage({
        type: "SET_MENU_ITEMS",
        items: [{ label: "Host menu item", key: "host-item", type: "text" }],
      })

      // Toolbar should now be visible
      expect(screen.getByTestId("stMainMenu")).toBeVisible()
    })

    it("shows toolbar in minimal mode when host toolbar items exist", () => {
      prepareHostCommunicationManager()

      // Set toolbar mode to minimal
      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.MINIMAL,
        },
      })

      // Initially no toolbar actions in minimal mode
      expect(screen.queryByTestId("stToolbarActions")).not.toBeInTheDocument()

      // Add host toolbar items
      fireWindowPostMessage({
        type: "SET_TOOLBAR_ITEMS",
        items: [
          {
            key: "favorite",
            icon: "star.svg",
          },
        ],
      })

      // Toolbar actions should now be visible
      expect(screen.getByTestId("stToolbarActions")).toBeVisible()
      expect(screen.getByTestId("stToolbarActionButton")).toBeVisible()
    })

    it("does not relay custom parent messages by default", () => {
      const hostCommunicationMgr = prepareHostCommunicationManager()

      const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})

      sendForwardMessage("parentMessage", {
        message: "random string",
      })

      expect(logErrorSpy).toHaveBeenCalled()
      expect(logErrorSpy.mock.calls[0][0]).toEqual(
        "Sending messages to the host is disabled in line with the platform policy."
      )

      expect(hostCommunicationMgr.sendMessageToHost).not.toHaveBeenCalledWith({
        type: "CUSTOM_PARENT_MESSAGE",
        message: "random string",
      })
    })

    it("relays custom parent messages when enabled", () => {
      const hostCommunicationMgr = prepareHostCommunicationManager({
        enableCustomParentMessages: true,
      })

      sendForwardMessage("parentMessage", {
        message: "random string",
      })

      expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
        type: "CUSTOM_PARENT_MESSAGE",
        message: "random string",
      })
    })

    it("uses host UPDATE_FROM_QUERY_PARAMS for rerun without echoing SET_QUERY_PARAM", async () => {
      const hostCommunicationMgr = prepareHostCommunicationManager()
      const connectionManager = getMockConnectionManager(true)

      sendNewSession({
        ...NEW_SESSION_JSON,
      })
      sendForwardMessage("pageInfoChanged", {
        queryString: "stale=oldvalue",
      })

      // @ts-expect-error - sendMessage is not typed as a vitest mock
      connectionManager.sendMessage.mockClear()
      // @ts-expect-error - sendMessageToHost is not typed as a vitest mock
      hostCommunicationMgr.sendMessageToHost.mockClear()

      fireWindowPostMessage({
        type: "UPDATE_FROM_QUERY_PARAMS",
        queryParams: "?fresh=newvalue",
      })

      await waitFor(() => {
        expect(connectionManager.sendMessage).toHaveBeenCalledTimes(1)
      })

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.queryString
      ).toBe("fresh=newvalue")

      const setQueryParamCalls = (
        hostCommunicationMgr.sendMessageToHost as Mock
      ).mock.calls.filter(call => call[0]?.type === "SET_QUERY_PARAM")
      expect(setQueryParamCalls).toHaveLength(0)
    })

    it("properly handles TERMINATE_WEBSOCKET_CONNECTION & RESTART_WEBSOCKET_CONNECTION messages", () => {
      prepareHostCommunicationManager()
      const connectionMgr = getMockConnectionManager()

      fireWindowPostMessage({
        type: "TERMINATE_WEBSOCKET_CONNECTION",
      })

      expect(connectionMgr.disconnect).toHaveBeenCalled()

      fireWindowPostMessage({
        type: "RESTART_WEBSOCKET_CONNECTION",
      })

      const newConnectionManager = getMockConnectionManager()
      expect(newConnectionManager).not.toBe(connectionMgr)

      // Ensure sessionInfo.last exists so check based on scriptRunState (wasRerunRequested)
      const sessionInfo = getStoredValue<SessionInfo>(SessionInfo)
      sessionInfo.setCurrent(mockSessionInfoProps())
      expect(sessionInfo.current).toBeTruthy()
      sessionInfo.setCurrent(mockSessionInfoProps())
      expect(sessionInfo.last).toBeTruthy()

      // Set up spy to verify triggered from handleConnectionStateChanged
      const sendUpdateWidgetsMessageSpy = vi.spyOn(
        getStoredValue<WidgetStateManager>(WidgetStateManager),
        "sendUpdateWidgetsMessage"
      )

      // Mock the connection manager's state change
      act(() => {
        getMockConnectionManagerProp("connectionStateChanged")(
          ConnectionState.CONNECTED
        )
      })

      // Ensure rerun back message triggered
      expect(sendUpdateWidgetsMessageSpy).toHaveBeenCalled()
    })

    it("attaches host-provided app metadata to metrics from the next run on", () => {
      prepareHostCommunicationManager()
      const setMetadataSpy = vi.spyOn(
        getStoredValue<MetricsManager>(MetricsManager),
        "setMetadata"
      )
      const metadata = { hostedAt: "community", creatorId: "creator" }

      fireWindowPostMessage({ type: "SET_METADATA", metadata })
      expect(setMetadataSpy).not.toHaveBeenCalled()

      sendNewSession(NEW_SESSION_JSON)
      expect(setMetadataSpy).toHaveBeenCalledExactlyOnceWith(metadata)
    })

    describe("blocks error dialogs when the host config option is set", () => {
      it("blocks script compile error dialog", () => {
        const hostCommunicationMgr = prepareHostCommunicationManager({
          blockErrorDialogs: true,
        })

        // send a session event forward message with a script compile error
        const sessionEvent = SessionEvent.create({
          scriptCompilationException: Exception.create({
            message: "random string",
          }),
        })
        sendForwardMessage("sessionEvent", sessionEvent)

        expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
          type: "CLIENT_ERROR_DIALOG",
          error: "scriptCompileError",
          message: "random string",
        })
      })

      it("block bad message format dialog", () => {
        const hostCommunicationMgr = prepareHostCommunicationManager({
          blockErrorDialogs: true,
        })

        // @ts-expect-error - send an unknown type of forward message
        sendForwardMessage("randomMessage", {})

        expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
          type: "CLIENT_ERROR_DIALOG",
          error: "Bad message format",
          message: 'Cannot handle type "undefined".',
        })
      })

      it("blocks page not found dialog", () => {
        const hostCommunicationMgr = prepareHostCommunicationManager({
          blockErrorDialogs: true,
        })

        // send a page not found forward message
        sendForwardMessage("pageNotFound", { pageName: "random page" })

        expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
          type: "CLIENT_ERROR_DIALOG",
          error: "Page not found",
          message:
            "You have requested page /random page, but no corresponding file was found in the app's pages/ directory. Running the app's main page.",
        })
      })

      it("blocks connection error dialog", () => {
        const hostCommunicationMgr = prepareHostCommunicationManager({
          blockErrorDialogs: true,
        })

        // Trigger a connection error dialog
        act(() => {
          getMockConnectionManagerProp("onConnectionError")({
            message: "Connection error message.",
          })
        })

        expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith({
          type: "CLIENT_ERROR_DIALOG",
          error: "Connection error",
          message: "Connection error message.",
        })
      })
    })
  })

  describe("page change URL handling", () => {
    let pushStateSpy: MockInstance

    beforeEach(() => {
      window.history.pushState({}, "", "/")
      pushStateSpy = vi.spyOn(window.history, "pushState")
    })

    afterEach(() => {
      pushStateSpy.mockRestore()
      window.history.pushState({}, "", "/")
      window.localStorage.clear()
      globalThis.__mockStreamlitConfig = {}
    })

    it("can switch to the main page from a different page", () => {
      renderApp(getProps())
      window.history.replaceState({}, "", "/page2")

      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("navigation", {
        appPages: [
          {
            pageScriptHash: "page_script_hash",
            pageName: "streamlit_app",
            isDefault: true,
          },
        ],
        pageScriptHash: "page_script_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      expect(window.history.pushState).toHaveBeenLastCalledWith({}, "", "/")
    })

    it("can switch to a non-main page", () => {
      renderApp(getProps())
      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [],
        pageScriptHash: "hash2",
      })

      sendForwardMessage("navigation", {
        appPages: [
          {
            pageScriptHash: "page_script_hash",
            pageName: "streamlit app",
            urlPathname: "streamlit_app",
            isDefault: true,
          },
          {
            pageScriptHash: "hash2",
            pageName: "page2",
            urlPathname: "page2",
          },
        ],
        pageScriptHash: "hash2",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      expect(window.history.pushState).toHaveBeenLastCalledWith(
        {},
        "",
        "/page2"
      )
    })

    it("does not retain the query string without embed params", () => {
      renderApp(getProps())
      window.history.pushState({}, "", "/?foo=bar")

      sendNewSession(NEW_SESSION_JSON)
      sendForwardMessage("navigation", {
        appPages: [
          {
            pageScriptHash: "page_script_hash",
            pageName: "streamlit app",
            urlPathname: "streamlit_app",
            isDefault: true,
          },
          {
            pageScriptHash: "hash2",
            pageName: "page2",
            urlPathname: "page2",
          },
        ],
        pageScriptHash: "page_script_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      expect(window.history.pushState).toHaveBeenLastCalledWith(
        {},
        "",
        "/?foo=bar"
      )
    })

    it("retains embed query params even if the page hash is different", async () => {
      const user = userEvent.setup({
        advanceTimers: advanceUserEventTimers,
        pointerEventsCheck: PointerEventsCheckLevel.Never,
      })
      const embedParams =
        "embed=true&embed_options=disable_scrolling&embed_options=show_padding"
      window.history.pushState({}, "", `/?${embedParams}`)
      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      const appPages = [
        {
          pageScriptHash: "toppage_hash",
          pageName: "streamlit app",
          urlPathname: "streamlit_app",
          isDefault: true,
        },
        {
          pageScriptHash: "subpage_hash",
          pageName: "page2",
          urlPathname: "page2",
        },
      ]

      // Because the page URL is already "/" pointing to the main page, no new history is pushed.
      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [],
        pageScriptHash: "toppage_hash",
      })

      sendForwardMessage("navigation", {
        appPages,
        pageScriptHash: "toppage_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      const navLinks = screen.queryAllByTestId("stSidebarNavLink")
      expect(navLinks).toHaveLength(2)

      const connectionManager = getMockConnectionManager()

      // Clear only the hostCommunicationMgr mock before navigation
      ;(hostCommunicationMgr.sendMessageToHost as Mock).mockClear()

      await user.click(navLinks[1])

      expect(
        // @ts-expect-error - sendMessage is not typed as a vitest mock
        connectionManager.sendMessage.mock.calls[0][0].rerunScript.queryString
      ).toBe(embedParams)

      // SET_QUERY_PARAM is sent to confirm the query params state to the host.
      // For embed params, they are preserved so the message contains them.
      const setQueryParamCalls = (
        hostCommunicationMgr.sendMessageToHost as Mock
      ).mock.calls.filter(call => call[0]?.type === "SET_QUERY_PARAM")
      expect(setQueryParamCalls).toHaveLength(1)
      expect(setQueryParamCalls[0][0].queryParams).toBe(`?${embedParams}`)
    })

    it("works with baseUrlPaths", () => {
      renderApp(getProps())
      vi.spyOn(getMockConnectionManager(), "getBaseUriParts").mockReturnValue({
        pathname: "/foo",
        hostname: "",
        port: "8501",
      } as URL)

      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [],
        pageScriptHash: "hash2",
      })

      sendForwardMessage("navigation", {
        appPages: [
          {
            pageScriptHash: "page_script_hash",
            pageName: "streamlit app",
            urlPathname: "streamlit_app",
            isDefault: true,
          },
          {
            pageScriptHash: "hash2",
            pageName: "page2",
            urlPathname: "page2",
          },
        ],
        pageScriptHash: "hash2",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      expect(window.history.pushState).toHaveBeenLastCalledWith(
        {},
        "",
        "/foo/page2"
      )
    })

    const mainPageAndPage2 = [
      {
        pageScriptHash: "page_script_hash",
        pageName: "streamlit app",
        urlPathname: "streamlit_app",
        isDefault: true,
      },
      {
        pageScriptHash: "hash2",
        pageName: "page2",
        urlPathname: "page2",
      },
    ]

    /** Runs the given page of an app with a main page and "page2". */
    const navigateTo = (pageScriptHash: string): void => {
      sendNewSession({ ...NEW_SESSION_JSON, appPages: [], pageScriptHash })
      sendForwardMessage("navigation", {
        appPages: mainPageAndPage2,
        pageScriptHash,
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })
    }

    describe("with a base path", () => {
      /** Renders the app with the given base path. */
      const renderAppAtBasePath = (pathname: string): void => {
        renderApp(getProps())
        vi.spyOn(
          getMockConnectionManager(),
          "getBaseUriParts"
        ).mockReturnValue({
          pathname,
          hostname: "",
          port: "",
        } as URL)
      }

      it.each([
        // A regular base path keeps its trailing slash for the main page.
        { basePath: "/foo", mainPageUrl: "/foo/" },
        // A base path that ends in an HTML file keeps the main page at the file.
        { basePath: "/app.html", mainPageUrl: "/app.html" },
      ])(
        "pushes $mainPageUrl for the main page at $basePath",
        ({ basePath, mainPageUrl }) => {
          renderAppAtBasePath(basePath)
          window.history.replaceState({}, "", `${basePath}/page2`)

          navigateTo("page_script_hash")

          expect(pushStateSpy).toHaveBeenLastCalledWith({}, "", mainPageUrl)
        }
      )

      it.each([
        { loadedPath: "/foo", mainPageUrl: "/foo" },
        { loadedPath: "/foo/", mainPageUrl: "/foo/" },
        // Loading a subpage doesn't tell which form the host serves.
        { loadedPath: "/foo/page2", mainPageUrl: "/foo/" },
      ])(
        "returns to $mainPageUrl if the page was loaded at $loadedPath",
        ({ loadedPath, mainPageUrl }) => {
          window.history.replaceState({}, "", loadedPath)
          renderAppAtBasePath("/foo")
          window.history.replaceState({}, "", "/foo/page2")

          navigateTo("page_script_hash")

          expect(pushStateSpy).toHaveBeenLastCalledWith({}, "", mainPageUrl)
        }
      )

      it("keeps the loaded path without a trailing slash when MAIN_PAGE_BASE_URL has one", () => {
        window.history.replaceState({}, "", "/foo")
        renderAppAtBasePath("/backend")
        globalThis.__mockStreamlitConfig.MAIN_PAGE_BASE_URL =
          "https://example.com/foo/"
        window.history.replaceState({}, "", "/foo/page2")

        navigateTo("page_script_hash")

        expect(pushStateSpy).toHaveBeenLastCalledWith({}, "", "/foo")
      })

      it("puts other pages below a base path that ends in an HTML file", () => {
        renderAppAtBasePath("/app.html")
        window.history.replaceState({}, "", "/app.html")

        navigateTo("hash2")

        expect(pushStateSpy).toHaveBeenLastCalledWith(
          {},
          "",
          "/app.html/page2"
        )
      })
    })

    it("doesn't push history on a file: page", () => {
      renderApp(getProps())
      const prevWindowLocation = window.location
      Object.defineProperty(window, "location", {
        value: { ...prevWindowLocation, protocol: "file:" },
        writable: true,
        configurable: true,
      })

      try {
        navigateTo("hash2")

        expect(pushStateSpy).not.toHaveBeenCalled()
      } finally {
        Object.defineProperty(window, "location", {
          value: prevWindowLocation,
          writable: true,
          configurable: true,
        })
      }
    })

    it("works with StreamlitConfig.MAIN_PAGE_BASE_URL", () => {
      renderApp(getProps())

      globalThis.__mockStreamlitConfig.MAIN_PAGE_BASE_URL =
        "http://example.com/foo"

      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [],
        pageScriptHash: "hash2",
      })

      sendForwardMessage("navigation", {
        appPages: [
          {
            pageScriptHash: "page_script_hash",
            pageName: "streamlit app",
            urlPathname: "streamlit_app",
            isDefault: true,
          },
          {
            pageScriptHash: "hash2",
            pageName: "page2",
            urlPathname: "page2",
          },
        ],
        pageScriptHash: "hash2",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      expect(window.history.pushState).toHaveBeenLastCalledWith(
        {},
        "",
        "/foo/page2"
      )
    })

    it("doesn't push a new history when the same page URL is already set", () => {
      renderApp(getProps())
      history.replaceState({}, "", "/") // The URL is set to the main page from the beginning.

      const appPages = [
        {
          pageScriptHash: "toppage_hash",
          pageName: "streamlit app",
          urlPathname: "streamlit_app",
          isDefault: true,
        },
        {
          pageScriptHash: "subpage_hash",
          pageName: "page2",
          urlPathname: "page2",
        },
      ]

      // Because the page URL is already "/" pointing to the main page, no new history is pushed.
      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [],
        pageScriptHash: "toppage_hash",
      })
      sendForwardMessage("navigation", {
        appPages,
        pageScriptHash: "toppage_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      expect(window.history.pushState).not.toHaveBeenCalled()
      // @ts-expect-error - pushState is not typed as a vitest mock
      window.history.pushState.mockClear()

      // When accessing a different page, a new history for that page is pushed.
      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [],
        pageScriptHash: "subpage_hash",
      })
      sendForwardMessage("navigation", {
        appPages,
        pageScriptHash: "subpage_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })
      expect(window.history.pushState).toHaveBeenLastCalledWith(
        {},
        "",
        "/page2"
      )
      // @ts-expect-error - pushState is not typed as a vitest mock
      window.history.pushState.mockClear()
    })

    it("doesn't push a duplicated history when rerunning", () => {
      renderApp(getProps())
      history.replaceState({}, "", "/page2") // Starting from a not main page.

      const appPages = [
        {
          pageScriptHash: "toppage_hash",
          pageName: "streamlit app",
          urlPathname: "streamlit_app",
          isDefault: true,
        },
        {
          pageScriptHash: "subpage_hash",
          pageName: "page2",
          urlPathname: "page2",
        },
      ]

      // Because the page URL is already "/" pointing to the main page, no new history is pushed.
      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [],
        pageScriptHash: "toppage_hash",
      })

      sendForwardMessage("navigation", {
        appPages,
        pageScriptHash: "toppage_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })

      expect(window.history.pushState).toHaveBeenLastCalledWith({}, "", "/")
      // @ts-expect-error - pushState is not typed as a vitest mock
      window.history.pushState.mockClear()

      // When running the same, e.g. clicking the "rerun" button,
      // the history is not pushed again.
      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages: [],
        pageScriptHash: "toppage_hash",
      })
      sendForwardMessage("navigation", {
        appPages,
        pageScriptHash: "toppage_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })
      expect(window.history.pushState).not.toHaveBeenCalled()
      // @ts-expect-error - pushState is not typed as a vitest mock
      window.history.pushState.mockClear()

      // When accessing a different page, a new history for that page is pushed.
      sendNewSession({
        ...NEW_SESSION_JSON,
        appPages,
        pageScriptHash: "subpage_hash",
      })
      sendForwardMessage("navigation", {
        appPages,
        pageScriptHash: "subpage_hash",
        position: Navigation.Position.SIDEBAR,
        sections: [],
      })
      expect(window.history.pushState).toHaveBeenLastCalledWith(
        {},
        "",
        "/page2"
      )
      // @ts-expect-error - pushState is not typed as a vitest mock
      window.history.pushState.mockClear()
    })
  })
})

describe("App toolbar, connection errors, and host config", () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  describe("Toolbar visibility in minimal mode", () => {
    beforeEach(() => {
      vi.mocked(isEmbed).mockReturnValue(false)
      vi.mocked(isToolbarDisplayed).mockReturnValue(false)
    })

    it("shows toolbar in minimal mode when app-defined About menu item exists", () => {
      renderApp(getProps())

      // Set toolbar mode to minimal
      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.MINIMAL,
        },
      })

      // Set About menu item via pageConfigChanged
      sendForwardMessage("pageConfigChanged", {
        menuItems: {
          aboutSectionMd: "Version X",
        },
      })

      // The toolbar should be visible because there's an About menu item
      expect(screen.getByTestId("stMainMenu")).toBeVisible()
    })

    it("shows toolbar in minimal mode when app-defined Get Help menu item exists", () => {
      renderApp(getProps())

      // Set toolbar mode to minimal
      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.MINIMAL,
        },
      })

      // Set Get Help menu item via pageConfigChanged
      sendForwardMessage("pageConfigChanged", {
        menuItems: {
          getHelpUrl: "https://example.com/help",
          hideGetHelp: false,
        },
      })

      // The toolbar should be visible because there's a Get Help menu item
      expect(screen.getByTestId("stMainMenu")).toBeVisible()
    })

    it("shows toolbar in minimal mode when app-defined Report a Bug menu item exists", () => {
      renderApp(getProps())

      // Set toolbar mode to minimal
      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.MINIMAL,
        },
      })

      // Set Report a Bug menu item via pageConfigChanged
      sendForwardMessage("pageConfigChanged", {
        menuItems: {
          reportABugUrl: "https://example.com/bug",
          hideReportABug: false,
        },
      })

      // The toolbar should be visible because there's a Report a Bug menu item
      expect(screen.getByTestId("stMainMenu")).toBeVisible()
    })

    it("hides toolbar in minimal mode when no menu items exist", () => {
      renderApp(getProps())

      // Set toolbar mode to minimal with no menu items
      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.MINIMAL,
        },
      })

      // The toolbar should not be visible because there are no menu items
      expect(screen.queryByTestId("stMainMenu")).not.toBeInTheDocument()
    })

    it("hides toolbar in minimal mode when menu items are hidden", () => {
      renderApp(getProps())

      // Set toolbar mode to minimal
      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.MINIMAL,
        },
      })

      // Set menu items but hide them
      sendForwardMessage("pageConfigChanged", {
        menuItems: {
          getHelpUrl: "https://example.com/help",
          hideGetHelp: true,
          reportABugUrl: "https://example.com/bug",
          hideReportABug: true,
        },
      })

      // The toolbar should not be visible because all menu items are hidden
      expect(screen.queryByTestId("stMainMenu")).not.toBeInTheDocument()
    })

    it("shows toolbar in non-minimal modes regardless of menu items", () => {
      renderApp(getProps())

      // Set toolbar mode to VIEWER (non-minimal)
      sendNewSession({
        ...NEW_SESSION_JSON,
        config: {
          ...NEW_SESSION_JSON.config,
          toolbarMode: Config.ToolbarMode.VIEWER,
        },
      })

      // The toolbar should be visible even without menu items
      expect(screen.getByTestId("stMainMenu")).toBeVisible()
    })
  })

  describe("Connection Error Handling", () => {
    const triggerConnectionError = (
      connectionManager: ConnectionManager,
      errorDetails: ErrorDetails
    ): void => {
      act(() => {
        // @ts-expect-error - connectionManager.props is private
        connectionManager.props.onConnectionError(errorDetails)
      })
    }

    describe("handleConnectionError", () => {
      it("displays connection error dialog when connection error occurs", () => {
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)

        triggerConnectionError(connectionManager, {
          message: "Network error: Unable to connect",
        })

        // Verify error dialog and message are displayed
        expect(screen.getByText("Connection error")).toBeVisible()
        expect(
          screen.getByText(/Network error: Unable to connect/)
        ).toBeVisible()
      })

      it("does not display error dialog if already dismissed", async () => {
        const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)

        // First error
        triggerConnectionError(connectionManager, {
          message: "Connection lost",
        })

        expect(screen.getByText("Connection error")).toBeVisible()

        // Dismiss the dialog
        const closeButton = screen.getByRole("button", { name: /close/i })
        await user.click(closeButton)

        expect(screen.queryByText("Connection error")).toBeNull()

        // Second error should not display
        triggerConnectionError(connectionManager, {
          message: "Another connection error",
        })

        expect(screen.queryByText("Connection error")).toBeNull()
      })

      it("sends error info to host when blockErrorDialogs is true", () => {
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)
        const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
          HostCommunicationManager
        )

        // Set blockErrorDialogs config
        act(() => {
          getMockConnectionManagerProp("onHostConfigResp")({
            blockErrorDialogs: true,
            allowedOrigins: [],
            useExternalAuthToken: false,
            enableCustomParentMessages: false,
          })
        })

        // Trigger error
        triggerConnectionError(connectionManager, {
          message: "Connection lost",
        })

        // Dialog should not be displayed
        expect(screen.queryByText("Connection error")).toBeNull()

        // But error should be sent to host
        expect(hostCommunicationMgr.sendMessageToHost).toHaveBeenCalledWith(
          expect.objectContaining({
            type: "CLIENT_ERROR_DIALOG",
            error: "Connection error",
            message: expect.stringContaining("Connection lost"),
          })
        )
      })

      it("displays error with DialogErrorMessage formatting", () => {
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)

        triggerConnectionError(connectionManager, {
          message: "Network Error: Unable to connect to server",
        })

        // Verify both error dialog and error message are displayed
        expect(screen.getByText("Connection error")).toBeVisible()
        expect(screen.getByText(/Network Error/)).toBeVisible()
      })
    })

    describe("connection state transitions with error dismissal", () => {
      it("resets dismissal state when reconnected", async () => {
        const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)

        // Trigger connection error
        triggerConnectionError(connectionManager, {
          message: "Connection lost",
        })

        expect(screen.getByText("Connection error")).toBeVisible()

        // Dismiss the dialog
        const closeButton = screen.getByRole("button", { name: /close/i })
        await user.click(closeButton)

        expect(screen.queryByText("Connection error")).toBeNull()

        // Simulate reconnection
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })

        // New error should be displayed after reconnection
        triggerConnectionError(connectionManager, {
          message: "New connection error",
        })

        expect(screen.getByText("Connection error")).toBeVisible()
        expect(screen.getByText(/New connection error/)).toBeVisible()
      })

      it("automatically rescinds error dialog on successful reconnection", () => {
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)

        // Set initial state to connected
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })

        sendNewSession(NEW_SESSION_JSON)

        // Trigger disconnection
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.PINGING_SERVER
          )
        })

        // Trigger connection error
        triggerConnectionError(connectionManager, {
          message: "Connection lost",
        })

        expect(screen.getByText("Connection error")).toBeVisible()

        // Reconnect (without dismissing dialog)
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })

        // Dialog should be automatically closed
        expect(screen.queryByText("Connection error")).toBeNull()
      })

      it("only rescinds CONNECTION_ERROR type dialogs on reconnection", () => {
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)

        // First, show a connection error dialog
        triggerConnectionError(connectionManager, {
          message: "Connection lost",
        })

        expect(screen.getByText("Connection error")).toBeVisible()

        // Simulate reconnection - should close the CONNECTION_ERROR dialog
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })

        // Connection error dialog should be closed
        expect(screen.queryByText("Connection error")).toBeNull()

        // Now test that other dialog types are not affected
        // This validates that only CONNECTION_ERROR dialogs are auto-closed
      })

      it("rescinds the error dialog without a rerun when reconnecting to an idle session", () => {
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)
        const widgetStateManager =
          getStoredValue<WidgetStateManager>(WidgetStateManager)

        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })
        sendNewSession(NEW_SESSION_JSON)
        sendForwardMessage("sessionStatusChanged", {
          runOnSave: false,
          scriptIsRunning: false,
        })

        // Disconnecting records the idle session in `sessionInfo.last`, which
        // the reconnect handler checks to decide whether a rerun is needed.
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.PINGING_SERVER
          )
        })
        triggerConnectionError(connectionManager, {
          message: "Connection lost",
        })
        expect(screen.getByText("Connection error")).toBeVisible()

        vi.mocked(widgetStateManager.sendUpdateWidgetsMessage).mockClear()
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })

        expect(screen.queryByText("Connection error")).not.toBeInTheDocument()
        expect(
          widgetStateManager.sendUpdateWidgetsMessage
        ).not.toHaveBeenCalled()
      })
    })

    describe("reconnection behavior", () => {
      it("requests script rerun on reconnection after interruption", () => {
        renderApp(getProps())
        const widgetStateManager =
          getStoredValue<WidgetStateManager>(WidgetStateManager)

        // Start with connected state
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })

        sendNewSession(NEW_SESSION_JSON)

        // Set script to running
        sendForwardMessage("sessionStatusChanged", {
          runOnSave: false,
          scriptIsRunning: true,
        })

        // Disconnect during script run
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.PINGING_SERVER
          )
        })

        const sendUpdateWidgetsMessageSpy = vi.spyOn(
          widgetStateManager,
          "sendUpdateWidgetsMessage"
        )
        sendUpdateWidgetsMessageSpy.mockClear()

        // Reconnect
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })

        // Should request rerun
        expect(sendUpdateWidgetsMessageSpy).toHaveBeenCalledWith(undefined)
      })

      it("handles multiple connection errors gracefully", () => {
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)

        // Trigger multiple errors
        triggerConnectionError(connectionManager, { message: "Error 1" })

        triggerConnectionError(connectionManager, { message: "Error 2" })

        triggerConnectionError(connectionManager, { message: "Error 3" })

        // Should only show the latest error
        expect(screen.getByText("Connection error")).toBeVisible()
        expect(screen.getByText(/Error 3/)).toBeVisible()
        expect(screen.queryByText(/Error 1/)).toBeNull()
        expect(screen.queryByText(/Error 2/)).toBeNull()
      })

      it("maintains dismissal state across multiple disconnections", async () => {
        const user = userEvent.setup({ advanceTimers: advanceUserEventTimers })
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)

        // First error
        triggerConnectionError(connectionManager, { message: "First error" })

        expect(screen.getByText("Connection error")).toBeVisible()

        // Dismiss the dialog
        const closeButton = screen.getByRole("button", { name: /close/i })
        await user.click(closeButton)

        expect(screen.queryByText("Connection error")).toBeNull()

        // Simulate multiple state changes without full reconnection
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.PINGING_SERVER
          )
        })

        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTING
          )
        })

        // Error should still not display (dismissal persists)
        triggerConnectionError(connectionManager, { message: "Another error" })

        expect(screen.queryByText("Connection error")).toBeNull()

        // Only full reconnection should reset dismissal
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.CONNECTED
          )
        })

        triggerConnectionError(connectionManager, {
          message: "Error after reconnect",
        })

        expect(screen.getByText("Connection error")).toBeVisible()
      })
    })

    describe("host communication integration", () => {
      it("handles host-requested reconnection", () => {
        renderApp(getProps())
        const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
          HostCommunicationManager
        )

        const restartWebsocketConnection =
          // @ts-expect-error - accessing private property for testing
          hostCommunicationMgr.props.restartWebsocketConnection

        const terminateWebsocketConnection =
          // @ts-expect-error - accessing private property for testing
          hostCommunicationMgr.props.terminateWebsocketConnection

        // First disconnect to set connectionManager to null
        act(() => {
          terminateWebsocketConnection()
        })

        // Clear the mock to count from zero
        vi.mocked(ConnectionManager).mockClear()

        // Now request reconnection
        act(() => {
          restartWebsocketConnection()
        })

        // Should have created a new ConnectionManager instance
        expect(ConnectionManager).toHaveBeenCalledTimes(1)
      })

      it("handles host-requested disconnection", () => {
        renderApp(getProps())
        const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
          HostCommunicationManager
        )
        const connectionManager = getMockConnectionManager(false)

        const terminateWebsocketConnection =
          // @ts-expect-error - accessing private property for testing
          hostCommunicationMgr.props.terminateWebsocketConnection

        // Simulate host requesting disconnection
        act(() => {
          terminateWebsocketConnection()
        })

        // Should disconnect
        expect(connectionManager.disconnect).toHaveBeenCalled()
      })

      it("logs error when not connected but trying to handle errors", () => {
        renderApp(getProps())
        const connectionManager = getMockConnectionManager(false)

        // Mock console.error to verify logging
        const logSpy = vi.spyOn(LOG, "error")

        // Mock isConnected to return false
        // @ts-expect-error - isConnected is not typed as a vitest mock
        connectionManager.isConnected.mockReturnValue(false)

        // Set connectionManager to null to simulate disconnected state
        act(() => {
          getMockConnectionManagerProp("connectionStateChanged")(
            ConnectionState.DISCONNECTED_FOREVER
          )
        })

        // Try to trigger connection error
        triggerConnectionError(connectionManager, {
          message: "Error while disconnected",
        })

        // Should still show error dialog even when disconnected
        expect(screen.getByText("Connection error")).toBeVisible()

        // Verify error was logged
        expect(logSpy).toHaveBeenCalledWith("Error while disconnected")

        logSpy.mockRestore()
      })
    })
  })

  describe("initial host config (fast-path)", () => {
    afterEach(() => {
      globalThis.__mockStreamlitConfig = {}
    })

    it("does not apply config when HOST_CONFIG is absent and proceeds with default behavior", () => {
      // Ensure StreamlitConfig is empty
      globalThis.__mockStreamlitConfig = {}

      renderApp(getProps())

      // Verify the app initializes properly with default behavior
      // ConnectionManager should be created (normal WebSocket connection flow)
      expect(ConnectionManager).toHaveBeenCalledTimes(1)

      // Verify that setAllowedOrigins and setMetricsConfig were NOT called
      // during app initialization (config will come from endpoint instead)
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      const metricsMgr = getStoredValue<MetricsManager>(MetricsManager)

      expect(hostCommunicationMgr.setAllowedOrigins).not.toHaveBeenCalled()
      expect(metricsMgr.setMetricsConfig).not.toHaveBeenCalled()

      // Verify the app is ready to receive config from the endpoint (default flow)
      // by checking that onHostConfigResp callback was passed to ConnectionManager
      const onHostConfigResp = getMockConnectionManagerProp("onHostConfigResp")
      expect(onHostConfigResp).toBeDefined()

      // Simulate receiving config from endpoint - this should work normally
      act(() => {
        onHostConfigResp({
          allowedOrigins: ["https://endpoint.example.com"],
          useExternalAuthToken: false,
          metricsUrl: "https://metrics.example.com",
          disableFullscreenMode: false,
          enableCustomParentMessages: false,
          mapboxToken: "",
          enforceDownloadInNewTab: false,
          blockErrorDialogs: false,
        })
      })

      // Verify that endpoint config was applied successfully
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledWith({
        allowedOrigins: ["https://endpoint.example.com"],
        useExternalAuthToken: false,
        enableCustomParentMessages: false,
        blockErrorDialogs: false,
      })
      expect(metricsMgr.setMetricsConfig).toHaveBeenCalledWith(
        "https://metrics.example.com"
      )
    })

    it("applies HOST_CONFIG values before ConnectionManager init", () => {
      const allowedOrigins = ["https://example.com", "https://other.com"]
      const metricsUrl = "postMessage"
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          allowedOrigins,
          useExternalAuthToken: true,
          metricsUrl,
        },
      }

      renderApp(getProps())

      // ConnectionManager should be created
      expect(ConnectionManager).toHaveBeenCalledTimes(1)

      // Verify that initial HOST_CONFIG values were applied
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      const metricsMgr = getStoredValue<MetricsManager>(MetricsManager)

      // Only provided fields are set (no defaults for unprovided fields)
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledWith({
        allowedOrigins,
        useExternalAuthToken: true,
        // enableCustomParentMessages and blockErrorDialogs omitted (undefined)
      })

      expect(metricsMgr.setMetricsConfig).toHaveBeenCalledWith(metricsUrl)
    })

    it("keeps window allowedOrigins when endpoint returns a superset", () => {
      const windowOrigins = ["https://window-origin.com"]
      const windowMetricsUrl = "postMessage"
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          allowedOrigins: windowOrigins,
          useExternalAuthToken: true,
          metricsUrl: windowMetricsUrl,
        },
      }

      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      const metricsMgr = getStoredValue<MetricsManager>(MetricsManager)

      // Clear initial calls from applyInitialHostConfig
      vi.mocked(hostCommunicationMgr.setAllowedOrigins).mockClear()
      vi.mocked(metricsMgr.setMetricsConfig).mockClear()

      // Simulate onHostConfigResp where endpoint returns a superset of origins.
      // Window config should remain authoritative for allowedOrigins.
      const onHostConfigResp = getMockConnectionManagerProp("onHostConfigResp")

      act(() => {
        onHostConfigResp({
          allowedOrigins: [
            "https://window-origin.com",
            "https://endpoint-origin.com",
          ],
          useExternalAuthToken: false,
          metricsUrl: "https://metrics.endpoint.com",
          disableFullscreenMode: false,
          enableCustomParentMessages: false,
          mapboxToken: "",
          enforceDownloadInNewTab: false,
          blockErrorDialogs: false,
        })
      })

      // Verify StreamlitConfig values took precedence.
      // HostCommunicationManager should still receive only windowOrigins here.
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledTimes(1)
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledWith({
        allowedOrigins: windowOrigins, // Window value, not endpoint superset
        useExternalAuthToken: true, // Window value, not endpoint
        enableCustomParentMessages: false,
        blockErrorDialogs: false,
      })

      expect(metricsMgr.setMetricsConfig).toHaveBeenCalledTimes(1)
      expect(metricsMgr.setMetricsConfig).toHaveBeenCalledWith(
        windowMetricsUrl // Window value, not endpoint
      )
    })

    it("uses endpoint values when StreamlitConfig HOST_CONFIG is not set", () => {
      // No HOST_CONFIG in StreamlitConfig
      globalThis.__mockStreamlitConfig = {}

      renderApp(getProps())

      const endpointOrigins = ["https://endpoint-origin.com"]
      const endpointMetricsUrl = "https://metrics.endpoint.com"

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      const metricsMgr = getStoredValue<MetricsManager>(MetricsManager)

      // Simulate onHostConfigResp
      const onHostConfigResp = getMockConnectionManagerProp("onHostConfigResp")

      act(() => {
        onHostConfigResp({
          allowedOrigins: endpointOrigins,
          useExternalAuthToken: false,
          metricsUrl: endpointMetricsUrl,
          disableFullscreenMode: true,
          enableCustomParentMessages: true,
          mapboxToken: "test-token",
          enforceDownloadInNewTab: true,
          blockErrorDialogs: false,
        })
      })

      // Verify endpoint values were used (no window values to override)
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledWith({
        allowedOrigins: endpointOrigins,
        useExternalAuthToken: false,
        enableCustomParentMessages: true,
        blockErrorDialogs: false,
      })

      expect(metricsMgr.setMetricsConfig).toHaveBeenCalledWith(
        endpointMetricsUrl
      )
    })

    it("applies partial HOST_CONFIG (metricsUrl optional)", () => {
      const windowOrigins = ["https://example.com"]
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          allowedOrigins: windowOrigins,
          useExternalAuthToken: true,
          // metricsUrl not set - should fall back to endpoint value
        },
      }

      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      const metricsMgr = getStoredValue<MetricsManager>(MetricsManager)

      // Clear initial calls from applyInitialHostConfig
      vi.mocked(hostCommunicationMgr.setAllowedOrigins).mockClear()
      vi.mocked(metricsMgr.setMetricsConfig).mockClear()

      // Should still work - allowedOrigins and useExternalAuthToken from StreamlitConfig,
      // metricsUrl from endpoint
      const onHostConfigResp = getMockConnectionManagerProp("onHostConfigResp")
      const endpointMetricsUrl = "https://metrics.endpoint.com"

      act(() => {
        onHostConfigResp({
          allowedOrigins: ["https://endpoint-origin.com"],
          useExternalAuthToken: false,
          metricsUrl: endpointMetricsUrl,
          disableFullscreenMode: false,
          enableCustomParentMessages: false,
          mapboxToken: "",
          enforceDownloadInNewTab: false,
          blockErrorDialogs: false,
        })
      })

      // Verify: allowedOrigins and useExternalAuthToken from window,
      // metricsUrl from endpoint (since not set in window config)
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledTimes(1)
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledWith({
        allowedOrigins: windowOrigins, // Window value
        useExternalAuthToken: true, // Window value
        enableCustomParentMessages: false,
        blockErrorDialogs: false,
      })

      expect(metricsMgr.setMetricsConfig).toHaveBeenCalledTimes(1)
      expect(metricsMgr.setMetricsConfig).toHaveBeenCalledWith(
        endpointMetricsUrl // Endpoint value (window had no metricsUrl)
      )
    })

    it("does not apply HOST_CONFIG when bypass validation fails (empty allowedOrigins)", () => {
      // HOST_CONFIG exists but with invalid/empty allowedOrigins
      // This should NOT be applied since it fails isHostConfigBypassEnabled() validation
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          allowedOrigins: [], // Empty - fails validation
          useExternalAuthToken: true,
        },
      }

      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      const metricsMgr = getStoredValue<MetricsManager>(MetricsManager)

      // Verify that setAllowedOrigins and setMetricsConfig were NOT called
      // during app initialization (since HOST_CONFIG fails bypass validation)
      expect(hostCommunicationMgr.setAllowedOrigins).not.toHaveBeenCalled()
      expect(metricsMgr.setMetricsConfig).not.toHaveBeenCalled()
    })

    it("does not apply HOST_CONFIG when BACKEND_BASE_URL is missing (bypass disabled)", () => {
      // HOST_CONFIG exists with valid AppConfig fields but BACKEND_BASE_URL is missing
      // Config should NOT be applied early since bypass mode is disabled
      // Config will be applied later through onHostConfigResp reconciliation instead
      globalThis.__mockStreamlitConfig = {
        // BACKEND_BASE_URL intentionally omitted - disables bypass
        HOST_CONFIG: {
          allowedOrigins: ["https://example.com"],
          useExternalAuthToken: true,
        },
      }

      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      const metricsMgr = getStoredValue<MetricsManager>(MetricsManager)

      // Verify that NO config was applied early (bypass mode is disabled)
      // Config will be applied through onHostConfigResp reconciliation
      expect(hostCommunicationMgr.setAllowedOrigins).not.toHaveBeenCalled()
      expect(metricsMgr.setMetricsConfig).not.toHaveBeenCalled()
    })

    it("does not apply HOST_CONFIG when bypass validation fails (missing useExternalAuthToken)", () => {
      // HOST_CONFIG exists but useExternalAuthToken is missing (not a boolean)
      // This should NOT be applied since it fails isHostConfigBypassEnabled() validation
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          allowedOrigins: ["https://example.com"],
          // useExternalAuthToken intentionally omitted
        },
      }

      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      const metricsMgr = getStoredValue<MetricsManager>(MetricsManager)

      // Verify that setAllowedOrigins and setMetricsConfig were NOT called
      expect(hostCommunicationMgr.setAllowedOrigins).not.toHaveBeenCalled()
      expect(metricsMgr.setMetricsConfig).not.toHaveBeenCalled()
    })

    // Tests for expanded HOST_CONFIG fields (all 9 fields)
    it("applies all AppConfig fields from HOST_CONFIG", () => {
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          allowedOrigins: ["https://example.com"],
          useExternalAuthToken: true,
          enableCustomParentMessages: true,
          blockErrorDialogs: true,
        },
      }

      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      // Verify setAllowedOrigins was called with all AppConfig fields
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledWith(
        expect.objectContaining({
          allowedOrigins: ["https://example.com"],
          useExternalAuthToken: true,
          enableCustomParentMessages: true,
          blockErrorDialogs: true,
        })
      )
    })

    it("applies all provided fields from HOST_CONFIG including LibConfig", () => {
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          // AppConfig
          allowedOrigins: ["https://example.com"],
          useExternalAuthToken: true,
          enableCustomParentMessages: true,
          // LibConfig fields (stored in state, tested via onHostConfigResp reconciliation)
          mapboxToken: "test-mapbox-token",
          disableFullscreenMode: true,
          enforceDownloadInNewTab: true,
          resourceCrossOriginMode: "use-credentials",
        },
      }

      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      // Verify AppConfig fields were applied (observable through manager calls)
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledWith(
        expect.objectContaining({
          allowedOrigins: ["https://example.com"],
          useExternalAuthToken: true,
          enableCustomParentMessages: true,
        })
      )
      // Note: LibConfig fields are stored in state and will be reconciled when
      // onHostConfigResp is called. Their precedence is tested in the reconciliation tests.
    })

    it("applies complete HOST_CONFIG with all 9 fields", () => {
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          // AppConfig
          allowedOrigins: ["https://example1.com", "https://example2.com"],
          useExternalAuthToken: true,
          enableCustomParentMessages: true,
          blockErrorDialogs: true,
          // LibConfig
          mapboxToken: "complete-mapbox-token",
          disableFullscreenMode: false,
          enforceDownloadInNewTab: true,
          resourceCrossOriginMode: "anonymous",
          // MetricsConfig
          metricsUrl: "postMessage",
        },
      }

      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      const metricsMgr = getStoredValue<MetricsManager>(MetricsManager)

      // Verify AppConfig fields (observable through manager calls)
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledWith(
        expect.objectContaining({
          allowedOrigins: ["https://example1.com", "https://example2.com"],
          useExternalAuthToken: true,
          enableCustomParentMessages: true,
          blockErrorDialogs: true,
        })
      )

      // Verify MetricsConfig field (observable through manager call)
      expect(metricsMgr.setMetricsConfig).toHaveBeenCalledWith("postMessage")

      // Note: LibConfig fields are stored in state and tested via reconciliation when
      // onHostConfigResp is called.
    })

    it("handles partial HOST_CONFIG with only some expanded fields", () => {
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          allowedOrigins: ["https://example.com"],
          useExternalAuthToken: true,
          // Only provide some expanded fields
          mapboxToken: "partial-token",
          enableCustomParentMessages: true,
          // Other fields omitted (will remain undefined until reconciliation)
        },
      }

      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      // Verify ONLY provided AppConfig fields are set (no defaults)
      // blockErrorDialogs is not provided, so it won't be in the object
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledWith({
        allowedOrigins: ["https://example.com"],
        useExternalAuthToken: true,
        enableCustomParentMessages: true,
        // blockErrorDialogs is omitted (undefined) - will be set during reconciliation
      })
      // Note: Partial LibConfig fields (mapboxToken) are stored in state and tested
      // via reconciliation when onHostConfigResp is called.
    })

    it("applies boolean false values correctly (not treated as undefined)", () => {
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          allowedOrigins: ["https://example.com"],
          useExternalAuthToken: false, // Explicitly false
          enableCustomParentMessages: false, // Explicitly false
          blockErrorDialogs: false, // Explicitly false
          disableFullscreenMode: false, // Explicitly false (in LibConfig)
          enforceDownloadInNewTab: false, // Explicitly false (in LibConfig)
        },
      }

      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )

      // Verify false values are preserved in AppConfig (observable through manager calls)
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalledWith(
        expect.objectContaining({
          useExternalAuthToken: false,
          enableCustomParentMessages: false,
          blockErrorDialogs: false,
        })
      )
      // Note: LibConfig false values (disableFullscreenMode, enforceDownloadInNewTab)
      // are stored in state and tested via reconciliation when onHostConfigResp is called.
    })

    it("does not apply any fields when bypass validation fails (empty allowedOrigins)", () => {
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          allowedOrigins: [], // Empty - fails bypass validation
          useExternalAuthToken: true,
          // Try to provide expanded fields
          enableCustomParentMessages: true,
          mapboxToken: "should-not-be-applied",
        },
      }

      renderApp(getProps())

      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      const metricsMgr = getStoredValue<MetricsManager>(MetricsManager)

      // Verify that NO config was applied (bypass validation failed)
      // Neither AppConfig nor LibConfig nor MetricsConfig should be applied
      expect(hostCommunicationMgr.setAllowedOrigins).not.toHaveBeenCalled()
      expect(metricsMgr.setMetricsConfig).not.toHaveBeenCalled()
    })

    // Test resourceCrossOriginMode in bypass mode
    // Note: Window config does not support deprecated setAnonymousCrossOriginPropertyOnMediaElements.
    // The deprecated field is only supported via endpoint response (non-bypass path).
    it("applies resourceCrossOriginMode from HOST_CONFIG in bypass mode", () => {
      globalThis.__mockStreamlitConfig = {
        BACKEND_BASE_URL: "https://backend.example.com",
        HOST_CONFIG: {
          allowedOrigins: ["https://example.com"],
          useExternalAuthToken: true,
          resourceCrossOriginMode: "use-credentials",
        },
      }

      renderApp(getProps())

      // Bypass enabled - resourceCrossOriginMode is applied
      const hostCommunicationMgr = getStoredValue<HostCommunicationManager>(
        HostCommunicationManager
      )
      expect(hostCommunicationMgr.setAllowedOrigins).toHaveBeenCalled()
    })
  })
})

describe("Skills install nudge", () => {
  beforeEach(() => {
    // Fake timers so the shared toast queue's close/exit-animation timers
    // flush deterministically (matches the native toast tests). Date.now() is
    // frozen, which also keeps the snooze-window math below stable.
    vi.useFakeTimers()
    mockWindowLocation("localhost")
    // The nudge is gated on a non-embedded, top-level app; pin embed off so
    // each test is explicit (the embedded case is covered by its own test).
    vi.mocked(isEmbed).mockReturnValue(false)
    window.localStorage.clear()
    window.sessionStorage.clear()
  })

  afterEach(() => {
    // Drain any app toasts a test enqueued into the shared (module-level)
    // queue so they can't leak into the next test, flushing exit-animation
    // timers. (The nudge itself is no longer a queued toast.)
    act(() => {
      toastQueue.visibleToasts.forEach(t => toastQueue.close(t.key))
    })
    act(() => {
      vi.runOnlyPendingTimers()
    })
    vi.clearAllTimers()
    vi.useRealTimers()
    // Restore any prototype spies (clearAllMocks does not undo spyOn).
    vi.restoreAllMocks()
  })

  /** Flush the install promise chain's microtasks and re-render. */
  const flushInstall = async (): Promise<void> => {
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
      await Promise.resolve()
    })
  }

  const sendRecommendingNewSession = (recommend = true): void => {
    sendNewSession({
      ...NEW_SESSION_JSON,
      initialize: {
        ...NEW_SESSION_JSON.initialize,
        recommendSkillsInstall: recommend,
      },
    })
  }

  it("shows the nudge and tracks an impression when recommended on localhost", () => {
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)

    sendRecommendingNewSession()

    expect(screen.getByTestId("stSkillsNudge")).toBeVisible()
    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeShown",
      surface: "toast",
    })
  })

  it.each([
    // Non-loopback keeps the label it has emitted since 1.59, so the existing
    // adoption funnel keeps resolving across the upgrade.
    ["non_loopback_private", "skillsNudgeSuppressedNonLocal:private"],
    ["non_loopback_unknown", "skillsNudgeSuppressedNonLocal:unknown"],
    // New reasons get the generic label.
    ["conflict", "skillsNudgeSuppressed:conflict"],
    ["check_failed", "skillsNudgeSuppressed:check_failed"],
  ])(
    "tracks a suppressed nudge (%s) without showing it",
    (reason, expectedLabel) => {
      renderApp(getProps())
      const metricsManager = getStoredValue<MetricsManager>(MetricsManager)

      // Server says the nudge was eligible but withheld it, and says why.
      sendNewSession({
        ...NEW_SESSION_JSON,
        initialize: {
          ...NEW_SESSION_JSON.initialize,
          recommendSkillsInstall: false,
          skillsNudgeSuppressedReason: reason,
        },
      })

      // The nudge is not shown...
      expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()
      // ...but the reason is recorded, so suppression is measurable instead of
      // silent. `conflict` matches the install-failure reason of the same cause,
      // so the two are comparable in one query.
      expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
        label: expectedLabel,
        surface: "toast",
      })
      // And no (false) impression is logged.
      expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
        label: "skillsNudgeShown",
        surface: "toast",
      })
    }
  )

  it("still shows the nudge after an earlier suppression, on reconnect", () => {
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)

    // Connect, and let a transient `check_failed` withhold the nudge.
    act(() => {
      getMockConnectionManagerProp("connectionStateChanged")(
        ConnectionState.CONNECTED
      )
    })
    sendNewSession({
      ...NEW_SESSION_JSON,
      initialize: {
        ...NEW_SESSION_JSON.initialize,
        recommendSkillsInstall: false,
        skillsNudgeSuppressedReason: "check_failed",
      },
    })
    expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()

    // Reconnect re-runs the first-session initialization. `check_failed` is
    // transient — the eligibility check threw, it did not decide against us — so
    // a now-eligible session must still be able to surface the nudge. Reusing the
    // shown-guard for suppression would withhold it until a full page reload.
    act(() => {
      getMockConnectionManagerProp("connectionStateChanged")(
        ConnectionState.PINGING_SERVER
      )
    })
    act(() => {
      getMockConnectionManagerProp("connectionStateChanged")(
        ConnectionState.CONNECTED
      )
    })
    sendRecommendingNewSession()

    expect(screen.getByTestId("stSkillsNudge")).toBeVisible()
    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeShown",
      surface: "toast",
    })
  })

  it("reports a suppression only once across a reconnect", () => {
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)

    const sendSuppressedNewSession = (): void => {
      sendNewSession({
        ...NEW_SESSION_JSON,
        initialize: {
          ...NEW_SESSION_JSON.initialize,
          recommendSkillsInstall: false,
          skillsNudgeSuppressedReason: "conflict",
        },
      })
    }

    act(() => {
      getMockConnectionManagerProp("connectionStateChanged")(
        ConnectionState.CONNECTED
      )
    })
    sendSuppressedNewSession()

    // A reconnect re-runs initialization, which must not double-count this
    // developer in the suppression metric.
    act(() => {
      getMockConnectionManagerProp("connectionStateChanged")(
        ConnectionState.PINGING_SERVER
      )
    })
    act(() => {
      getMockConnectionManagerProp("connectionStateChanged")(
        ConnectionState.CONNECTED
      )
    })
    sendSuppressedNewSession()

    const suppressions = (
      metricsManager.enqueue as ReturnType<typeof vi.fn>
    ).mock.calls.filter(
      ([event, payload]) =>
        event === "menuClick" &&
        payload?.label === "skillsNudgeSuppressed:conflict"
    )
    expect(suppressions).toHaveLength(1)
  })

  it("tracks the impression only once across a reconnect", () => {
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)

    // Connect and show the nudge (first impression).
    act(() => {
      getMockConnectionManagerProp("connectionStateChanged")(
        ConnectionState.CONNECTED
      )
    })
    sendRecommendingNewSession()
    expect(screen.getByTestId("stSkillsNudge")).toBeVisible()

    // Drop and re-establish the connection. The reconnect re-runs the
    // first-session initialization, which must NOT re-log the impression.
    act(() => {
      getMockConnectionManagerProp("connectionStateChanged")(
        ConnectionState.PINGING_SERVER
      )
    })
    act(() => {
      getMockConnectionManagerProp("connectionStateChanged")(
        ConnectionState.CONNECTED
      )
    })
    sendRecommendingNewSession()

    const shownImpressions = (
      metricsManager.enqueue as ReturnType<typeof vi.fn>
    ).mock.calls.filter(
      ([event, payload]) =>
        event === "menuClick" && payload?.label === "skillsNudgeShown"
    )
    expect(shownImpressions).toHaveLength(1)
  })

  it("does not show the nudge when the server does not recommend it", () => {
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)

    sendRecommendingNewSession(false)

    expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()
    expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeShown",
      surface: "toast",
    })
  })

  it("does not show the nudge when not on localhost", () => {
    mockWindowLocation("myapp.streamlit.app")
    renderApp(getProps())

    sendRecommendingNewSession()

    expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()
  })

  it("does not show the nudge in an embedded app", () => {
    // Embedded (?embed=true) apps are chromeless and live inside someone
    // else's page; a pinned CTA card there is inappropriate, so skip it even
    // on localhost when the server otherwise recommends the install.
    vi.mocked(isEmbed).mockReturnValue(true)
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)

    sendRecommendingNewSession()

    expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()
    expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeShown",
      surface: "toast",
    })
  })

  it("does not show the nudge when localStorage is unavailable", () => {
    // Fail closed: if we can't remember a snooze / "don't show again", don't
    // nudge at all. Simulate a locked-down browser (private mode / storage
    // disabled) by making the probe that localStorageAvailable() uses throw.
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("storage disabled")
    })
    renderApp(getProps())

    sendRecommendingNewSession()

    expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()
  })

  it("does not show the nudge once permanently dismissed", () => {
    window.localStorage.setItem("stSkillsNudgeDismissed", "true")
    renderApp(getProps())

    sendRecommendingNewSession()

    expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()
  })

  it("does not show the nudge while snoozed within the last 24h", () => {
    window.localStorage.setItem("stSkillsNudgeSnoozedAt", String(Date.now()))
    renderApp(getProps())

    sendRecommendingNewSession()

    expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()
  })

  it("shows the nudge again once the snooze window has lapsed", () => {
    // A snooze timestamp older than the 24h window must no longer suppress it.
    const thirtySixHoursMs = 36 * 60 * 60 * 1000
    window.localStorage.setItem(
      "stSkillsNudgeSnoozedAt",
      String(Date.now() - thirtySixHoursMs)
    )
    renderApp(getProps())

    sendRecommendingNewSession()

    expect(screen.getByTestId("stSkillsNudge")).toBeVisible()
  })

  it("tracks install clicks", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    sendRecommendingNewSession()

    await user.click(screen.getByRole("button", { name: "Enable skills" }))

    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstall",
      surface: "toast",
    })
  })

  it("tracks a successful install and shows where skills landed", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const installSpy = vi
      .spyOn(BackendOperationClient.prototype, "requestInstallSkills")
      .mockResolvedValue({ detail: "Installed to .agents/skills" })
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    sendRecommendingNewSession()

    await user.click(screen.getByRole("button", { name: "Enable skills" }))
    await flushInstall()

    expect(screen.getByText("Skills enabled")).toBeVisible()
    expect(screen.getByText("Installed to .agents/skills")).toBeVisible()
    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallSucceeded",
      surface: "toast",
    })
    // The failure outcome must not be reported on success.
    expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallFailed",
      surface: "toast",
    })
    expect(installSpy).toHaveBeenCalledTimes(1)
  })

  it("tracks a failed install and surfaces the error", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    vi.spyOn(
      BackendOperationClient.prototype,
      "requestInstallSkills"
    ).mockRejectedValue(new Error("install blew up"))
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    sendRecommendingNewSession()

    await user.click(screen.getByRole("button", { name: "Enable skills" }))
    await flushInstall()

    expect(screen.getByText("install blew up")).toBeVisible()
    // Failure is a distinct retry state; no success confirmation shows.
    expect(screen.getByRole("button", { name: "Retry" })).toBeVisible()
    expect(screen.queryByText("Skills enabled")).not.toBeInTheDocument()
    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallFailed",
      surface: "toast",
    })
    expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallSucceeded",
      surface: "toast",
    })
  })

  it("appends the server failure reason to the install-failed label", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    // The server classifies the failure (e.g. a filesystem write failure on a
    // locked-down target dir) and the rejected error carries a machine-readable
    // reason from the fixed vocabulary.
    vi.spyOn(
      BackendOperationClient.prototype,
      "requestInstallSkills"
    ).mockRejectedValue(
      Object.assign(new Error("Could not write ~/.claude/skills/..."), {
        reason: "write_failed",
      })
    )
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    sendRecommendingNewSession()

    await user.click(screen.getByRole("button", { name: "Enable skills" }))
    await flushInstall()

    // The reason is a label suffix (mirroring skillsNudgeSuppressedNonLocal:<locality>)
    // so the funnel can break install failures down by cause.
    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallFailed:write_failed",
      surface: "toast",
    })
    expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallFailed",
      surface: "toast",
    })
  })

  it("tags a rerouted install with the server's fallback reason", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    // Installs the server reroutes from project mode to a global copy carry WHY.
    // Symlinks being unavailable machine-wide (Windows without Developer Mode) is a
    // different problem from a single link failing, so the label keeps them apart.
    vi.spyOn(
      BackendOperationClient.prototype,
      "requestInstallSkills"
    ).mockResolvedValue({
      detail: "Installed to ~/.agents/skills",
      fallbackReason: "symlinks_unsupported",
    })
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    sendRecommendingNewSession()

    await user.click(screen.getByRole("button", { name: "Enable skills" }))
    await flushInstall()

    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallSucceeded:symlinks_unsupported",
      surface: "toast",
    })
    // The plain success label must not also fire (it would double-count).
    expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallSucceeded",
      surface: "toast",
    })
  })

  it("tracks a safety-gate refusal as Refused, not Failed", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    // The server prefixes gate reasons with `refused:` — the install was declined
    // before it was attempted, so it must not inflate the install-failure rate.
    // Label construction is unit-tested in skillsNudge.test.ts; this asserts App
    // routes a refusal to the distinct EVENT, which is the funnel discontinuity
    // this PR introduces and the one thing a unit test cannot see.
    vi.spyOn(
      BackendOperationClient.prototype,
      "requestInstallSkills"
    ).mockRejectedValue(
      Object.assign(
        new Error("Skills install is not available in this environment."),
        { reason: "refused:non_loopback" }
      )
    )
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    sendRecommendingNewSession()

    await user.click(screen.getByRole("button", { name: "Enable skills" }))
    await flushInstall()

    // The prefix is stripped, so the gate name stays readable in the label.
    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallRefused:non_loopback",
      surface: "toast",
    })
    // A refusal is not a failure and must stay off the failure funnel.
    expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallFailed:refused:non_loopback",
      surface: "toast",
    })
    expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallFailed",
      surface: "toast",
    })
  })

  it("counts a dropped-connection install separately from a failure", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    vi.spyOn(
      BackendOperationClient.prototype,
      "requestInstallSkills"
    ).mockRejectedValue(new Error(CONNECTION_CLOSED_MESSAGE))
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    sendRecommendingNewSession()

    await user.click(screen.getByRole("button", { name: "Enable skills" }))
    await flushInstall()

    // A dropped connection may mean the install actually completed, so it is
    // tracked as a distinct outcome — not a failure (which would over-count the
    // funnel) — and surfaced with a reassuring, retry-friendly message.
    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallDropped",
      surface: "toast",
    })
    expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstallFailed",
      surface: "toast",
    })
    expect(screen.getByText(/Lost connection during install/)).toBeVisible()
    expect(screen.getByRole("button", { name: "Retry" })).toBeVisible()
  })

  it("snoozes and tracks the dismiss (✕) control", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    sendRecommendingNewSession()

    await user.click(screen.getByRole("button", { name: "Close" }))
    // Flush the toast's exit-animation timer so it leaves the DOM.
    act(() => {
      vi.runOnlyPendingTimers()
    })

    expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()
    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeSnoozed",
      surface: "toast",
    })
    expect(window.localStorage.getItem("stSkillsNudgeSnoozedAt")).toBeTruthy()
  })

  it("permanently dismisses and tracks Don't show again", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    // Spy on the server-side marker write so we verify the dual-store dismissal:
    // a cleared localStorage in another browser must still stay suppressed.
    const dismissSpy = vi
      .spyOn(BackendOperationClient.prototype, "requestDismissSkillsNudge")
      .mockResolvedValue(undefined)
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    sendRecommendingNewSession()

    await user.click(screen.getByRole("button", { name: "Don't show again" }))
    // Flush the toast's exit-animation timer so it leaves the DOM.
    act(() => {
      vi.runOnlyPendingTimers()
    })

    expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()
    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeDontShowAgain",
      surface: "toast",
    })
    // Both stores are written: the browser flag AND the server-side marker.
    expect(window.localStorage.getItem("stSkillsNudgeDismissed")).toBe("true")
    expect(dismissSpy).toHaveBeenCalledTimes(1)
  })

  it("persists 'Don't show again' through the server and logs a warning when the server rejects it", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const logWarnSpy = vi.spyOn(LOG, "warn").mockImplementation(() => {})
    renderApp(getProps())
    const connectionManager = getMockConnectionManager(true)
    sendRecommendingNewSession()

    await user.click(screen.getByRole("button", { name: "Don't show again" }))

    const backMsg = (connectionManager.sendMessage as Mock).mock.calls
      .map(([msg]) => msg)
      .find(msg => msg.type === "backendOperationRequest")
    expect(backMsg.backendOperationRequest).toEqual(
      expect.objectContaining({
        sessionId: "sessionId",
        dismissSkillsNudge: expect.anything(),
      })
    )
    expect(logWarnSpy).not.toHaveBeenCalledWith(
      "Failed to persist skills nudge dismissal",
      expect.anything()
    )

    sendForwardMessage("backendOperationResponse", {
      requestId: backMsg.backendOperationRequest.requestId,
      errorMsg: "Read-only file system",
    })
    await flushInstall()

    expect(logWarnSpy).toHaveBeenCalledWith(
      "Failed to persist skills nudge dismissal",
      expect.objectContaining({ message: "Read-only file system" })
    )
  })

  it("stays visible while an app toast comes and goes (coexistence)", () => {
    renderApp(getProps())
    sendRecommendingNewSession()
    expect(screen.getByTestId("stSkillsNudge")).toBeVisible()

    // The app fires its own st.toast. It must coexist with the nudge, not
    // replace or suppress it — the nudge outranks transient app toasts.
    act(() => {
      toastQueue.add({ body: "app toast message" }, { timeout: 4000 })
    })
    expect(screen.getByText("app toast message")).toBeVisible()
    // The nudge is still there alongside the app toast.
    expect(screen.getByTestId("stSkillsNudge")).toBeVisible()

    // The app toast expires on its own timer; the persistent nudge outlives it
    // (it never fades on a timer and is only dismissed by an explicit action).
    act(() => {
      vi.advanceTimersByTime(8000)
    })
    act(() => {
      vi.runOnlyPendingTimers()
    })
    expect(screen.queryByText("app toast message")).not.toBeInTheDocument()
    expect(screen.getByTestId("stSkillsNudge")).toBeVisible()
  })

  /** Connect, mark the script running, (optionally) recommend skills, select a page. */
  const connectRunRecommendNavigate = (recommend = true): void => {
    act(() => {
      getMockConnectionManagerProp("connectionStateChanged")(
        ConnectionState.CONNECTED
      )
    })
    sendForwardMessage("sessionStatusChanged", {
      runOnSave: false,
      scriptIsRunning: true,
    })
    sendRecommendingNewSession(recommend)
    sendForwardMessage("navigation", {
      appPages: [
        {
          pageScriptHash: "page_script_hash",
          pageName: "streamlit app",
          urlPathname: "streamlit_app",
          isDefault: true,
        },
      ],
      pageScriptHash: "page_script_hash",
      position: Navigation.Position.SIDEBAR,
      sections: [],
    })
  }

  /** Render an uncaught-style exception element into the app body. */
  const sendErrorElement = (deltaPath: number[] = [0, 0]): void => {
    sendForwardMessage(
      "delta",
      {
        type: "newElement",
        newElement: {
          type: "exception",
          exception: {
            type: "StreamlitAPIException",
            message: "boom",
            stackTrace: ["line 1"],
            isWarning: false,
            // Streamlit-raised error: this is what scopes the callout in.
            isStreamlitException: true,
          },
        },
      },
      { deltaPath, activeScriptHash: "hash1" }
    )
  }

  /**
   * Snooze the proactive toast so the in-error callout becomes the active
   * surface. With the toast snoozed it stays hidden (mutual exclusion), while
   * the callout intentionally ignores the snooze — mirroring the spec: an
   * error is a higher-intent moment than a snoozed proactive nudge. Call
   * before renderApp; the snooze is read during session initialization.
   */
  const snoozeToastSoCalloutShows = (): void => {
    window.localStorage.setItem(
      SKILLS_NUDGE_SNOOZED_AT_KEY,
      String(Date.now())
    )
  }

  it("keeps the callout mutually exclusive with the toast, showing it only once the toast is dismissed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const installSpy = vi
      .spyOn(BackendOperationClient.prototype, "requestInstallSkills")
      .mockResolvedValue({ detail: "Installed to .agents/skills" })
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)

    connectRunRecommendNavigate()
    sendErrorElement()

    // The proactive toast owns the screen; while it's up the in-error callout
    // is suppressed (mutual exclusion), even on a Streamlit-raised error...
    const nudge = await screen.findByTestId("stSkillsNudge")
    expect(nudge).toBeVisible()
    await screen.findByTestId("stException")
    expect(
      screen.queryByTestId("stSkillsInstallCallout")
    ).not.toBeInTheDocument()
    // ...and no errorCallout impression is logged while it's hidden.
    expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeShown",
      surface: "errorCallout",
    })

    // Dismiss the toast (its ✕ snoozes + closes it). An error is a
    // higher-intent moment than a snoozed proactive nudge, so — with the toast
    // gone — the callout now takes over. The 24h snooze does not gate it.
    await user.click(within(nudge).getByRole("button", { name: "Close" }))
    const callout = await screen.findByTestId("stSkillsInstallCallout")
    expect(callout).toBeVisible()
    expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()
    // The callout's impression is attributed to the error-callout surface.
    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeShown",
      surface: "errorCallout",
    })

    // Installing from the callout is likewise attributed to errorCallout.
    await user.click(
      within(callout).getByRole("button", { name: "Enable skills" })
    )
    expect(metricsManager.enqueue).toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeInstall",
      surface: "errorCallout",
    })
    expect(installSpy).toHaveBeenCalledTimes(1)
  })

  it("does not show the in-error callout in an embedded app", async () => {
    // Embedded (?embed=true) apps are chromeless; neither surface should show
    // even on an error. This specifically guards the callout's !isEmbed gate
    // (embedding does not affect the exception box's own localhost link gate).
    vi.mocked(isEmbed).mockReturnValue(true)
    renderApp(getProps())
    connectRunRecommendNavigate()
    sendErrorElement()

    await screen.findByTestId("stException")
    expect(screen.queryByTestId("stSkillsNudge")).not.toBeInTheDocument()
    expect(
      screen.queryByTestId("stSkillsInstallCallout")
    ).not.toBeInTheDocument()
  })

  it("does not show the in-error callout when not on localhost", async () => {
    mockWindowLocation("myapp.streamlit.app")
    renderApp(getProps())
    connectRunRecommendNavigate()
    sendErrorElement()

    await screen.findByTestId("stException")
    expect(
      screen.queryByTestId("stSkillsInstallCallout")
    ).not.toBeInTheDocument()
  })

  it("does not show the in-error callout when the server does not recommend it", async () => {
    // recommendSkillsInstall is the feature's primary, server-driven gate.
    // Everything else is eligible (localhost, non-embed, storage available, a
    // Streamlit-raised error, no prior dismissal), so this isolates that gate:
    // with recommend=false the callout must stay hidden and log no impression.
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    connectRunRecommendNavigate(false)
    sendErrorElement()

    await screen.findByTestId("stException")
    expect(
      screen.queryByTestId("stSkillsInstallCallout")
    ).not.toBeInTheDocument()
    expect(metricsManager.enqueue).not.toHaveBeenCalledWith("menuClick", {
      label: "skillsNudgeShown",
      surface: "errorCallout",
    })
  })

  it("does not show the in-error callout once the nudge was permanently dismissed", async () => {
    // A prior "Don't show again" must suppress BOTH surfaces. The toast is
    // gated out by its own dismissal check (so !showSkillsNudge is true and
    // would otherwise let the callout through), leaving the callout's own
    // !isSkillsNudgeDismissed() gate as the load-bearing one under test.
    window.localStorage.setItem("stSkillsNudgeDismissed", "true")
    renderApp(getProps())
    connectRunRecommendNavigate()
    sendErrorElement()

    await screen.findByTestId("stException")
    expect(
      screen.queryByTestId("stSkillsInstallCallout")
    ).not.toBeInTheDocument()
  })

  it("does not show the in-error callout when localStorage is unavailable", async () => {
    // Fail closed: without storage we can't honor a future dismissal, so the
    // callout (like the toast) must not appear. Simulate a locked-down browser.
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("storage disabled")
    })
    renderApp(getProps())
    connectRunRecommendNavigate()
    sendErrorElement()

    await screen.findByTestId("stException")
    expect(
      screen.queryByTestId("stSkillsInstallCallout")
    ).not.toBeInTheDocument()
  })

  it("does not re-offer the callout after skills are installed this session", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    vi.spyOn(
      BackendOperationClient.prototype,
      "requestInstallSkills"
    ).mockResolvedValue({ detail: "Installed to .agents/skills" })
    snoozeToastSoCalloutShows()
    renderApp(getProps())
    connectRunRecommendNavigate()
    sendErrorElement([0, 0])

    // Install from the callout (the toast is snoozed, so it's the live surface).
    const callout = await screen.findByTestId("stSkillsInstallCallout")
    await user.click(
      within(callout).getByRole("button", { name: "Enable skills" })
    )
    await act(async () => {
      await Promise.resolve()
    })
    // The success confirmation lingers, then the callout removes itself.
    act(() => {
      vi.advanceTimersByTime(3000)
    })
    expect(
      screen.queryByTestId("stSkillsInstallCallout")
    ).not.toBeInTheDocument()

    // A later error in the same session must NOT re-offer the install — the
    // skills are already installed (the server only re-detects next session).
    //
    // The first error box has to go FIRST. It's still mounted (only its local
    // dismissed flag hid the callout) and the shared slot is released on unmount
    // only — so simply adding a second error would be refused the slot and this
    // test would pass on that alone, proving nothing about
    // `skillsInstalledThisSession`.
    sendForwardMessage(
      "delta",
      {
        type: "newElement",
        newElement: { type: "text", text: { body: "ok" } },
      },
      { deltaPath: [0, 0] }
    )
    await act(async () => {
      await Promise.resolve()
    })
    expect(screen.queryByTestId("stException")).not.toBeInTheDocument()

    // Slot is now free, so a fresh eligible error could claim it — and must not.
    sendErrorElement([0, 1])
    await act(async () => {
      await Promise.resolve()
    })
    await screen.findByTestId("stException")
    expect(
      screen.queryByTestId("stSkillsInstallCallout")
    ).not.toBeInTheDocument()
  })

  it("logs the errorCallout impression only once even when the error remounts", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    snoozeToastSoCalloutShows()
    renderApp(getProps())
    const metricsManager = getStoredValue<MetricsManager>(MetricsManager)
    connectRunRecommendNavigate()
    sendErrorElement([0, 0])
    await screen.findByTestId("stSkillsInstallCallout")

    const shownCount = (): number =>
      (metricsManager.enqueue as ReturnType<typeof vi.fn>).mock.calls.filter(
        ([event, payload]) =>
          event === "menuClick" &&
          payload?.label === "skillsNudgeShown" &&
          payload?.surface === "errorCallout"
      ).length
    expect(shownCount()).toBe(1)

    // Replace the error with a non-error element so the callout unmounts...
    sendForwardMessage(
      "delta",
      {
        type: "newElement",
        newElement: { type: "text", text: { body: "ok" } },
      },
      { deltaPath: [0, 0], activeScriptHash: "hash1" }
    )
    await waitFor(() =>
      expect(
        screen.queryByTestId("stSkillsInstallCallout")
      ).not.toBeInTheDocument()
    )

    // ...then bring the error back so the callout remounts. The impression must
    // NOT be logged again (once per page load, like the toast).
    sendErrorElement([0, 0])
    await screen.findByTestId("stSkillsInstallCallout")
    expect(shownCount()).toBe(1)
  })
})
