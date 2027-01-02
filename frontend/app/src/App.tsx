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

import { createRef, type JSX, PureComponent, type ReactNode } from "react"

import { enableMapSet, enablePatches } from "immer"
import { getLogger } from "loglevel"
import { flushSync } from "react-dom"

import AppView from "@streamlit/app/src/components/AppView/AppView"
import DeployButton from "@streamlit/app/src/components/DeployButton/DeployButton"
import { GlobalHotkeys } from "@streamlit/app/src/components/GlobalHotkeys/GlobalHotkeys"
import MainMenu from "@streamlit/app/src/components/MainMenu/MainMenu"
import {
  isSkillsNudgeDismissed,
  isSkillsNudgeDroppedConnection,
  isSkillsNudgeSnoozed,
  setSkillsNudgeDismissed,
  setSkillsNudgeSnoozed,
  SKILLS_NUDGE_DROPPED_MESSAGE,
  skillsNudgeInstallFailureLabel,
  skillsNudgeInstallSuccessLabel,
  skillsNudgeSuppressedLabel,
} from "@streamlit/app/src/components/SkillsNudgeToast/skillsNudge"
import SkillsNudgeToast from "@streamlit/app/src/components/SkillsNudgeToast/SkillsNudgeToast"
import StatusWidget from "@streamlit/app/src/components/StatusWidget/StatusWidget"
import StreamlitContextProvider from "@streamlit/app/src/components/StreamlitContextProvider"
import { DialogType } from "@streamlit/app/src/components/StreamlitDialog/constants"
import DialogErrorMessage from "@streamlit/app/src/components/StreamlitDialog/DialogErrorMessage"
import {
  type ConnectionErrorProps,
  type DialogProps,
  type ScriptCompileErrorProps,
  StreamlitDialog,
  type WarningProps,
} from "@streamlit/app/src/components/StreamlitDialog/StreamlitDialog"
import type { UserSettings } from "@streamlit/app/src/components/StreamlitDialog/UserSettings"
import ToolbarActions from "@streamlit/app/src/components/ToolbarActions/ToolbarActions"
import withScreencast, {
  type ScreenCastHOC,
} from "@streamlit/app/src/hocs/withScreencast/withScreencast"
import { useViewportSize } from "@streamlit/app/src/hooks/useViewportSize"
import { MetricsManager } from "@streamlit/app/src/MetricsManager"
import { SessionEventDispatcher } from "@streamlit/app/src/SessionEventDispatcher"
import { StyledApp } from "@streamlit/app/src/styled-components"
import getBrowserInfo from "@streamlit/app/src/util/getBrowserInfo"
import {
  type AppConfig,
  type AppConnectionManager,
  ConnectionManager,
  type ConnectionManagerProps,
  ConnectionState,
  DefaultStreamlitEndpoints,
  type ErrorDetails,
  type IHostConfigProperties,
  isHostConfigBypassEnabled,
  type LibConfig,
  parseUriIntoBaseParts,
  type ReceivedMessageSize,
  type StreamlitEndpoints,
  type StreamlitEndpointsProps,
} from "@streamlit/connection"
import {
  AppRoot,
  BackendOperationClient,
  type CircularBuffer,
  ComponentRegistry,
  createAutoTheme,
  createCustomThemes,
  createFormsData,
  createPresetThemes,
  CUSTOM_THEME_AUTO_NAME,
  darkTheme,
  type DeployedAppMetadata,
  ensureError,
  ensureHotkeysFilterConfigured,
  extractPageNameFromPathName,
  FileUploadClient,
  type FormsData,
  generateUID,
  getElementId,
  getEmbeddingIdClassName,
  getEmbedOptions,
  getIFrameEnclosingApp,
  getLocaleLanguage,
  getPreferredTheme,
  getQueryString,
  getScreencastTimestamp,
  getTimezone,
  getTimezoneOffset,
  getUrl,
  handleFavicon,
  hashString,
  hasLightBackgroundColor,
  hasOpenUserDialog,
  HostCommunicationManager,
  type IMenuItem,
  INITIAL_SCRIPT_RUN_ID,
  isEmbed,
  isInChildFrame,
  isKeyboardEventFromEditableTarget,
  isOembed,
  isPaddingDisplayed,
  isPresetTheme,
  isScrollingHidden,
  isToolbarDisplayed,
  type IToolbarItem,
  lightTheme,
  mark,
  measure,
  normalizeQueryString,
  notUndefined,
  preserveEmbedQueryParams,
  type PresetThemeName,
  ScriptRunState,
  SessionInfo,
  sortThemeInputKeys,
  type ThemeConfig,
  toExportedTheme,
  WidgetStateManager,
} from "@streamlit/lib"
import {
  type AppPage,
  type AuthRedirect,
  type AutoRerun,
  type BackendOperationResponse,
  BackMsg,
  Config,
  type CustomThemeConfig,
  type Delta,
  type FileURLsResponse,
  ForwardMsg,
  type ForwardMsgMetadata,
  type GitInfo,
  type Initialize,
  type Logo,
  Navigation,
  type NewSession,
  PageConfig,
  type PageInfo,
  type PageNotFound,
  PageProfile,
  type ParentMessage,
  type SessionEvent,
  type SessionStatus,
  type StopAutoRerun,
  type WidgetStates,
} from "@streamlit/protobuf"
import {
  isLocalhost,
  isNullOrUndefined,
  localStorageAvailable,
  notNullOrUndefined,
  StreamlitConfig,
} from "@streamlit/utils"

import { showDevelopmentOptions } from "./showDevelopmentOptions"
// Import @font-face rules for app and icon fonts
import "@streamlit/app/src/assets/css/fonts.css"
import { AppNavigation, type MaybeStateUpdate } from "./util/AppNavigation"
import {
  includeIfDefined,
  reconcileHostConfigValues,
} from "./util/hostConfigHelpers"
import { ReceivedMessagesTracker } from "./util/ReceivedMessagesTracker"
import {
  type FinishedRun,
  getFinishedRun,
  getRunIdentity,
  type RunIdentity,
} from "./util/runIdentity"
import type { ThemeManager } from "./util/useThemeManager"

// vite config builds global variable PACKAGE_METADATA
declare const PACKAGE_METADATA: {
  version: string
}

/**
 * Lets a host that runs the app without a Streamlit server, such as Pyodide in
 * a Web Worker, replace how the app talks to its backend. The app calls each
 * function in place of the matching default constructor, and calls
 * `createConnectionManager` again when the host restarts the connection.
 *
 * The connection manager must not report `CONNECTED` before
 * `createConnectionManager` returns, or the app can't request its first run.
 */
export interface BackendOverrides {
  createConnectionManager?: (
    props: ConnectionManagerProps
  ) => AppConnectionManager
  createEndpoints?: (props: StreamlitEndpointsProps) => StreamlitEndpoints
}

export interface Props extends BackendOverrides {
  screenCast: ScreenCastHOC
  theme: ThemeManager
  streamlitExecutionStartedAt: number
  isMobileViewport: boolean
}

interface State {
  connectionState: ConnectionState
  elements: AppRoot
  isFullScreen: boolean
  scriptRunId: string
  scriptName: string
  appHash: string | null
  scriptRunState: ScriptRunState
  userSettings: UserSettings
  dialog?: DialogProps | null
  connectionErrorDismissed: boolean
  layout: PageConfig.Layout
  initialSidebarState: PageConfig.SidebarState
  initialSidebarWidth?: number
  menuItems?: PageConfig.MenuItems.$Properties | null
  allowRunOnSave: boolean
  scriptFinishedHandlers: (() => void)[]
  toolbarMode: Config.ToolbarMode
  showErrorLinks: Config.ShowErrorLinks
  disableDataExport: boolean
  themeHash: string
  gitInfo: GitInfo.$Properties | null
  formsData: FormsData
  hideTopBar: boolean
  hideSidebarNav: boolean
  expandSidebarNav: boolean
  sidebarNavVisibleItems?: number
  navigationPosition: Navigation.Position
  appPages: AppPage.$Properties[]
  navSections: string[]
  /** Hash of the page the server last confirmed (via NewSession, Navigation, or PageNotFound). */
  currentPageScriptHash: string
  /**
   * Destination page hash awaiting its confirming full-app `NewSession`, or
   * `null` when no switch is pending. While set, it drives the active nav
   * highlight, hides outgoing page elements, and serves as the target for
   * reruns without an explicit page (shared widgets, main-menu Rerun).
   * `currentPageScriptHash` retains the confirmed page for page-change
   * query-param filtering and telemetry.
   */
  pendingPageScriptHash: string | null
  // In MPAv2, the main page is executed before and after the current
  // page. The main page is the script the app is started with, and the current
  // page is the dynamically loaded page-script. In MPAv1, the main page holds
  // no relevance as only one page loads at a time.
  mainScriptHash: string
  latestRunTime: number
  fragmentIdsThisRun: Array<string>
  // Monotonic counter bumped on every scriptFinished message; lets widgets
  // detect that a run completed. Consumed by ChatInput.
  scriptRunFinishedSequence: number
  // Fragments that ran in the run that just finished; empty for full-script
  // runs, and may contain more than one. Consumed by ChatInput.
  scriptRunFinishedFragmentIds: Array<string>
  // host communication info
  isOwner: boolean
  hostMenuItems: IMenuItem[]
  hostToolbarItems: IToolbarItem[]
  hostHideSidebarNav: boolean
  sidebarChevronDownshift: number
  pageLinkBaseUrl: string
  queryParams: string
  deployedAppMetadata: DeployedAppMetadata
  libConfig: LibConfig
  appConfig: AppConfig
  inputsDisabled: boolean
  scriptChangedOnDisk: boolean
  // Whether the framework "install skills" nudge is currently shown. Set once
  // per page load in handleInitialization when the server recommends it (and
  // the localhost / dismissal / snooze gates pass), and cleared when the
  // developer installs, snoozes (✕), or picks "Don't show again".
  showSkillsNudge: boolean

  /**
   * Whether the server recommended installing the bundled agent skills this
   * session (agent present, skills not installed, not headless, no permanent
   * dismissal marker). Drives the in-error "install skills" callout, which
   * gates on it every render — independent of the one-shot toast logic above.
   */
  recommendSkillsInstall: boolean

  /**
   * Set once skills are installed this session (from any surface). The server
   * only re-detects an install on a new session, so this hides the in-error
   * callout (and any further nudge) for the rest of the current session.
   */
  skillsInstalledThisSession: boolean

  /**
   * Set once an install has genuinely failed this session (not merely dropped
   * its connection). The cause is environmental — a blocked target, a read-only
   * directory — so it will fail again, and without this every later error would
   * offer the same doomed install.
   */
  skillsInstallFailedThisSession: boolean
}

export const LOG = getLogger("App")

/**
 * Maximum 32-bit signed integer delay supported by browser `setInterval`
 * (~24.8 days). Clamping prevents large `run_every` values from overflowing
 * into a 1ms spin loop.
 */
const MAX_TIMER_DELAY_MS = 2_147_483_647

/**
 * Matches a base path that ends in an HTML file, such as a page served at
 * `/app.html` by a host that embeds the app. The main page then stays at that
 * path instead of `/app.html/`.
 */
const HTML_FILE_PATH_RE = /\.html?$/i

/**
 * Returns a new_session's run identity, or a placeholder full-app run when the
 * message has none (an old recorded stream, or a backend from another build).
 * The placeholder is a fresh ID, never INITIAL_SCRIPT_RUN_ID, because that ID
 * makes the app report that no script has run yet.
 */
function getNewSessionRunIdentity(
  metadata?: ForwardMsgMetadata | null
): RunIdentity {
  const runIdentity = getRunIdentity(metadata)
  if (runIdentity) {
    return runIdentity
  }
  LOG.error("Received a new_session message without run identity metadata.")
  return { scriptRunId: generateUID(), fragmentIds: [], rerunRequestId: 0 }
}

declare global {
  interface Window {
    streamlitDebug: {
      clearForwardMsgCache: () => void
      disconnectWebsocket: () => void
      shutdownRuntime: () => void
    }
    iFrameResizer: {
      heightCalculationMethod: () => number
    }
    __streamlit_profiles__?: Record<
      string,
      CircularBuffer<{
        phase: "mount" | "update" | "nested-update"
        actualDuration: number
        baseDuration: number
        startTime: number
        commitTime: number
      }>
    >
  }
}

export class App extends PureComponent<Props, State> {
  private readonly endpoints: StreamlitEndpoints

  private readonly sessionInfo = new SessionInfo()

  private readonly metricsMgr = new MetricsManager(this.sessionInfo)

  private readonly receivedMessagesTracker = new ReceivedMessagesTracker()

  private readonly sessionEventDispatcher = new SessionEventDispatcher()

  private connectionManager: AppConnectionManager | null

  private readonly widgetMgr: WidgetStateManager

  private readonly hostCommunicationMgr: HostCommunicationManager

  private readonly uploadClient: FileUploadClient

  private readonly componentRegistry: ComponentRegistry

  private readonly embeddingId: string = generateUID()

  /**
   * Whether the page was loaded through oEmbed. Read once at load because
   * `utm_medium` is not preserved across page navigation and apps can remove
   * it with `st.query_params`.
   */
  private readonly isLoadedViaOembed: boolean = isOembed()

  /**
   * Ref to the root app container element.
   * Used by components like Sidebar to detect clicks inside/outside the app.
   */
  private readonly appRootRef = createRef<HTMLDivElement>()

  /** Client for backend operation requests (lazy loading, validation, etc.) */
  private readonly backendOperationClient: BackendOperationClient

  private readonly appNavigation: AppNavigation

  private isInitializingConnectionManager: boolean = true

  /** The path the page was loaded with, before any in-app navigation. */
  private readonly initialPathname: string = window.location.pathname

  /**
   * The query string last written to `state.queryParams`. A bound widget's
   * change writes the URL and sends its rerun from a timer, which can fire
   * before React applies the matching state update (as in WebKit), so reruns
   * read this field instead.
   */
  private latestQueryParams = normalizeQueryString(window.location.search)

  /**
   * Best-effort signal for attributing runs to a history navigation: whether a
   * NewSession arrived after the latest rerun request. That NewSession can still
   * belong to an earlier request.
   */
  private hasReceivedNewSession: boolean = false

  /**
   * Memoizes the main-script-filtered render tree while `pendingPageScriptHash`
   * is set so unrelated re-renders keep stable `AppRoot` references.
   */
  private pendingPageElementsCache: {
    elements: AppRoot
    mainScriptHash: string
    result: AppRoot
  } | null = null

  /**
   * History-navigation PageInfo should use replaceState, not pushState, so the
   * restored back/forward entry is not duplicated. Only relevant when the
   * backend changes the query string during a history rerun; an unchanged
   * query string never reaches the history API (see applyQueryStringToUrl).
   *
   * Attribution is best-effort (PageInfo has no run id):
   * - {@link rerunEpoch}: increments on every rerun request the frontend sends.
   *   Also sent as the request's rerunRequestId for message cache expiry.
   * - {@link historyNavigationEpoch}: set to that epoch on a history BackMsg;
   *   advanced with the epoch only for an auto-rerun that immediately follows
   *   a still-pending history BackMsg (no NewSession yet, no intervening
   *   non-history BackMsg) — matching backend sticky coalesce. Left unchanged
   *   on other non-history BackMsgs; cleared on a superseding NewSession
   *   (epoch mismatch) or on a successful finish for the latest run.
   * - PageInfo uses replaceState while historyNavigationEpoch !== null.
   * - FINISHED_EARLY_FOR_RERUN does not clear the epoch.
   *
   * Known limitation: a stale history NewSession after a newer non-history
   * BackMsg can clear the epoch early (same class as hasReceivedNewSession).
   * Closing that requires a run id on PageInfo.
   */
  private rerunEpoch: number = 0
  private historyNavigationEpoch: number | null = null

  // Active `run_every` auto-rerun timers, keyed by fragment id. These are
  // imperative resources (setInterval handles), so they live outside of React
  // state. Keying by fragment id lets us keep a single timer per fragment: we
  // reuse the running timer when a fragment re-registers with the same interval
  // (so frequent ancestor reruns don't reset its countdown), and only restart
  // it when the interval changes. The stored `interval` (in seconds) is what we
  // compare against on re-registration.
  private readonly autoRerunIntervals: Map<
    string,
    { timer: ReturnType<typeof setInterval>; interval: number }
  > = new Map()

  /**
   * Fragment `run_every` intervals (seconds, keyed by fragment id) saved when
   * a full-app `NewSession` clears them, including across interrupted runs.
   * Restored if the run stops in its widget callbacks, since no fragment
   * reruns to re-register them.
   */
  private autoRerunIntervalsBeforeFullRun: Map<string, number> | null = null

  /**
   * Active page-level `st.set_page_config(run_every=...)` auto-rerun timer and
   * its interval in seconds.
   *
   * - `resetPageAutoRerunState` clears it on full reruns, Stop, full-app
   *   `NewSession`, and unmount.
   * - `applyPendingPageAutoRerun` arms it on script finish so slow runs
   *   complete before the next countdown starts.
   */
  private pageAutoRerun: {
    timer: ReturnType<typeof setInterval>
    interval: number
  } | null = null

  /**
   * Latest `run_every` value (in seconds) from `PageConfig` during the current
   * run, which `handleScriptFinished` applies once the run completes:
   * - `undefined`: no `set_page_config` call in this run passed `run_every`.
   * - `0`: explicit disable (`run_every=None`).
   * - `> 0`: interval in seconds to arm once the run finishes.
   */
  private pendingPageAutoRerunSeconds: number | undefined = undefined

  /**
   * Run ID whose `PageConfig` messages and finish may update the page timer,
   * or `null` while detached (after a full rerun request or Stop, until the
   * next full-run `NewSession`). Unlike `hasReceivedNewSession`, a queued
   * fragment rerun request doesn't reset it, so an in-flight full run still
   * applies its pending interval.
   */
  private pageAutoRerunRunId: string | null = null

  /**
   * Interval (in seconds) of an active page auto-rerun timer suspended by a
   * full rerun that hasn't finished yet, or `null` when none is suspended.
   * Stays set across `NewSession` until the run finishes (or resets on
   * Stop/page change), so `handleConnectionStateChanged` requests a recovery
   * rerun on reconnect and a full run redirected into a keyed fragment rerun
   * (`st.rerun("<fragment>")`) restores the timer.
   */
  private suspendedPageAutoRerunSeconds: number | null = null

  /**
   * Fragment IDs of user-initiated fragment reruns (`fragmentId` set,
   * `isAutoRerun !== true`) awaiting `NewSession`. `sendRerunBackMsg` adds IDs
   * only while page auto-rerun is active, suspended, or pending; page ticks
   * skip while this set is non-empty.
   */
  private readonly pendingUserFragmentIds: Set<string> = new Set()

  /**
   * Script run IDs of currently executing user-initiated fragment runs. Page
   * auto-rerun ticks skip while this set or `pendingUserFragmentIds` is
   * non-empty, or `hasPendingFragmentFollowup` is set, so a tick cannot
   * preempt the fragment runner and drop one-shot triggers (e.g. button clicks
   * or form submits).
   */
  private readonly runningUserFragmentRunIds: Set<string> = new Set()

  /**
   * Whether a running user-initiated fragment finished with
   * `FINISHED_EARLY_FOR_RERUN` (`st.rerun(scope="fragment")` or
   * `st.rerun("<fragment>")`) and is awaiting its follow-up `NewSession`.
   * `handleNewSession` consumes this flag on the next fragment `NewSession`
   * and treats that run as user-initiated regardless of which fragment IDs
   * run.
   */
  private hasPendingFragmentFollowup: boolean = false

  // Whether the skills-install nudge has been shown this page load.
  // `handleInitialization` re-runs on websocket reconnect, so this guards
  // against enqueuing a duplicate nudge and against logging multiple
  // `skillsNudgeShown` events (which would inflate the adoption funnel). Reset
  // only by a full page reload (a new App instance).
  private skillsNudgeShown: boolean = false

  // Whether a suppression reason has been reported this page load. Tracked
  // separately from `skillsNudgeShown` so recording a suppression does NOT
  // prevent the nudge from appearing later in the same page load: eligibility is
  // recomputed on every rerun, and `check_failed` in particular is transient (a
  // thrown eligibility check), so a single bad rerun must not withhold the nudge
  // until the user reloads. Deduping the two events independently still keeps a
  // reconnect from inflating either count.
  private skillsNudgeSuppressionReported: boolean = false

  // Same once-per-page-load guard for the in-error callout's impression: the
  // callout remounts whenever its error box remounts (across reruns), but the
  // adoption funnel should count one "shown" per session per surface — matching
  // the toast above — so a recurring error can't inflate the errorCallout count.
  private errorCalloutShown: boolean = false

  // Session-constant part of the in-error callout's gate. `isLocalhost()`,
  // `isEmbed()`, and `localStorageAvailable()` don't change within a session,
  // and `localStorageAvailable()` does a synchronous write probe — so compute
  // them once (lazily) instead of on every render. The callout gate reaches
  // this only after `recommendSkillsInstall` short-circuits, so apps without
  // the agent recommendation never pay for it. (The dismissal check stays
  // per-render, since a "don't show again" can flip it mid-session.)
  private cachedSkillsCalloutEnvEligible?: boolean

  // The install currently in flight, if any, so both surfaces share one
  // operation instead of racing two against the same target tree. Cleared when
  // it settles. See handleSkillsNudgeInstall.
  private inFlightSkillsInstall: Promise<string | undefined> | null = null

  private get skillsCalloutEnvEligible(): boolean {
    // A stored false is a real cached answer, so only fill an unset value.
    const eligible =
      this.cachedSkillsCalloutEnvEligible ??
      (isLocalhost() && !isEmbed() && localStorageAvailable())
    this.cachedSkillsCalloutEnvEligible = eligible
    return eligible
  }

  public constructor(props: Props) {
    super(props)

    // Register hotkey filter:
    ensureHotkeysFilterConfigured()

    // Initialize immerjs
    enablePatches()
    enableMapSet()

    this.state = {
      connectionState: ConnectionState.INITIAL,
      elements: AppRoot.empty("", true), // Blank Main Script Hash for initial render
      isFullScreen: false,
      scriptName: "",
      scriptRunId: INITIAL_SCRIPT_RUN_ID,
      appHash: null,
      scriptRunState: ScriptRunState.NOT_RUNNING,
      userSettings: {
        wideMode: false,
        runOnSave: false,
      },
      connectionErrorDismissed: false,
      layout: PageConfig.Layout.CENTERED,
      initialSidebarState: PageConfig.SidebarState.AUTO,
      initialSidebarWidth: undefined,
      menuItems: undefined,
      allowRunOnSave: true,
      scriptFinishedHandlers: [],
      showErrorLinks: Config.ShowErrorLinks.SHOW_ERROR_LINKS_AUTO,
      disableDataExport: false,
      // Initialize themeHash to empty string to ensure the first processThemeInput
      // call always processes the theme (whether null or custom theme from server).
      // This prevents the bug where a cached custom theme isn't cleared when the
      // server sends null, because null and undefined both hash to the same value.
      themeHash: "",
      gitInfo: null,
      formsData: createFormsData(),
      appPages: [],
      navSections: [],
      currentPageScriptHash: "",
      pendingPageScriptHash: null,
      mainScriptHash: "",
      // We set hideTopBar to true by default because this information isn't
      // available on page load (we get it when the script begins to run), so
      // the user would see top bar elements for a few ms if this defaulted to
      // false. hideSidebarNav doesn't have this issue (app pages and the value
      // of the config option are received simultaneously), but we set it to
      // true as well for consistency.
      hideTopBar: true,
      hideSidebarNav: true,
      expandSidebarNav: false,
      toolbarMode: Config.ToolbarMode.MINIMAL,
      latestRunTime: performance.now(),
      fragmentIdsThisRun: [],
      scriptRunFinishedSequence: 0,
      scriptRunFinishedFragmentIds: [],
      // Information sent from the host
      isOwner: false,
      hostMenuItems: [],
      hostToolbarItems: [],
      hostHideSidebarNav: false,
      sidebarChevronDownshift: 0,
      pageLinkBaseUrl: "",
      // Initialize from URL so bound widget params from shared links are
      // preserved on first page navigation (before handlePageInfoChanged fires).
      queryParams: this.latestQueryParams,
      deployedAppMetadata: {},
      libConfig: {},
      appConfig: {},
      inputsDisabled: false,
      navigationPosition: Navigation.Position.SIDEBAR,
      scriptChangedOnDisk: false,
      showSkillsNudge: false,
      recommendSkillsInstall: false,
      skillsInstalledThisSession: false,
      skillsInstallFailedThisSession: false,
    }

    this.connectionManager = null

    this.widgetMgr = new WidgetStateManager({
      sendRerunBackMsg: this.sendRerunBackMsg,
      formsDataChanged: formsData => this.setState({ formsData }),
    })

    // Sync widget URL changes to App state for page navigation preservation.
    this.widgetMgr.setQueryParamsChangeHandler(this.syncQueryParams)

    this.hostCommunicationMgr = new HostCommunicationManager({
      streamlitExecutionStartedAt: props.streamlitExecutionStartedAt,
      sendRerunBackMsg: (
        widgetStates?: WidgetStates,
        pageScriptHash?: string,
        queryStringOverride?: string
      ) => {
        // HostCommunicationManager omits fragmentId and isAutoRerun; App.sendRerunBackMsg
        // takes those before queryStringOverride.
        this.sendRerunBackMsg(
          widgetStates,
          undefined,
          pageScriptHash,
          undefined,
          queryStringOverride
        )
      },
      closeModal: this.closeDialog,
      stopScript: this.stopScript,
      rerunScript: this.rerunScript,
      clearCache: this.clearCache,
      sendAppHeartbeat: this.sendAppHeartbeat,
      setInputsDisabled: inputsDisabled => {
        this.setState({ inputsDisabled })
      },
      themeChanged: this.handleThemeMessage,
      pageChanged: pageScriptHash => this.onPageChange(pageScriptHash),
      isOwnerChanged: isOwner => this.setState({ isOwner }),
      fileUploadClientConfigChanged: config => {
        if (this.endpoints.setFileUploadClientConfig !== undefined) {
          this.endpoints.setFileUploadClientConfig(config)
        }
      },
      hostMenuItemsChanged: hostMenuItems => {
        this.setState({ hostMenuItems })
      },
      hostToolbarItemsChanged: hostToolbarItems => {
        this.setState({ hostToolbarItems })
      },
      hostHideSidebarNavChanged: hostHideSidebarNav => {
        this.setState({ hostHideSidebarNav })
      },
      sidebarChevronDownshiftChanged: sidebarChevronDownshift => {
        this.setState({ sidebarChevronDownshift })
      },
      pageLinkBaseUrlChanged: pageLinkBaseUrl => {
        this.setState({ pageLinkBaseUrl })
      },
      queryParamsChanged: queryParams => {
        this.latestQueryParams = queryParams
        this.setState({ queryParams })
      },
      deployedAppMetadataChanged: deployedAppMetadata => {
        this.setState({ deployedAppMetadata })
      },
      restartWebsocketConnection: () => {
        if (!this.connectionManager) {
          // Performing an intentional restart - we want the script to rerun on load
          // so setting RERUN_REQUESTED so handleConnectionStateChanged triggers it
          this.setState({ scriptRunState: ScriptRunState.RERUN_REQUESTED })
          this.initializeConnectionManager()
        }
      },
      terminateWebsocketConnection: () => {
        this.connectionManager?.disconnect()
        this.connectionManager = null
      },
      printApp: this.printCallback,
    })

    const endpointsProps: StreamlitEndpointsProps = {
      getServerUri: this.getBaseUriParts,
      csrfEnabled: true,
      sendClientError: (
        component: string,
        error: string | number,
        message: string,
        source: string,
        customComponentName?: string
      ) => {
        this.hostCommunicationMgr.sendMessageToHost({
          type: "CLIENT_ERROR",
          component,
          error,
          message,
          source,
          customComponentName,
        })
      },
    }
    this.endpoints =
      props.createEndpoints?.(endpointsProps) ??
      new DefaultStreamlitEndpoints(endpointsProps)

    this.uploadClient = new FileUploadClient({
      sessionInfo: this.sessionInfo,
      endpoints: this.endpoints,
      // A form cannot be submitted if it contains a FileUploader widget
      // that's currently uploading. We write that state here, in response
      // to a FileUploadClient callback. The FormSubmitButton element
      // reads the state.
      formsWithPendingRequestsChanged: formIds =>
        this.widgetMgr.setFormsWithUploadsInProgress(formIds),
      requestFileURLs: this.requestFileURLs,
    })

    this.componentRegistry = new ComponentRegistry(this.endpoints)

    this.appNavigation = new AppNavigation(
      this.hostCommunicationMgr,
      this.maybeUpdatePageUrl,
      this.onPageNotFound,
      this.onPageIconChanged
    )

    this.backendOperationClient = new BackendOperationClient({
      sendRequest: request => {
        // Check connection before sending to fail fast instead of timing out
        if (!this.isServerConnected() || !this.sessionInfo.isSet) {
          throw new Error(
            "Cannot send backend operation request: not connected to server"
          )
        }
        const backMsg = new BackMsg({ backendOperationRequest: request })
        backMsg.type = "backendOperationRequest"
        this.sendBackMsg(backMsg)
      },
      getSessionId: () => this.sessionInfo.current.sessionId,
    })

    window.streamlitDebug = {
      clearForwardMsgCache: this.debugClearForwardMsgCache,
      disconnectWebsocket: this.debugDisconnectWebsocket,
      shutdownRuntime: this.debugShutdownRuntime,
    }
  }

  private applyInitialHostConfig(): void {
    // Apply window host configuration early when bypass mode is enabled.
    //
    // When bypass is enabled: WebSocket connects immediately (before host-config endpoint),
    // so we need to apply window config early to enable host communication & apply app/lib configs
    // for the first render.
    //
    // When bypass is disabled: WebSocket waits for host-config endpoint anyway,
    // so window config will be applied during reconciliation in onHostConfigResp.
    //
    // This ensures we only set state when necessary and keeps the logic clear:
    // - Bypass path: Apply ONLY provided window config early, reconcile when endpoint responds
    // - Default path: Wait for endpoint, apply reconciled config once
    //
    // Note: We only set values that are explicitly provided. Components
    // are designed to handle undefined config values gracefully.
    // The endpoint response will fill in any missing values during reconciliation.
    if (!isHostConfigBypassEnabled()) {
      return
    }

    // isHostConfigBypassEnabled() guarantees HOST_CONFIG exists and has valid
    // allowedOrigins (non-empty array) and useExternalAuthToken (boolean)
    // eslint-disable-next-line @typescript-eslint/no-non-null-assertion
    const hostConfig = StreamlitConfig.HOST_CONFIG!

    // Build AppConfig with only provided fields - don't set defaults
    // Required fields are guaranteed by isHostConfigBypassEnabled()
    const appConfig: AppConfig = includeIfDefined<AppConfig>({
      // eslint-disable-next-line @typescript-eslint/no-non-null-assertion
      allowedOrigins: hostConfig.allowedOrigins!,
      // eslint-disable-next-line @typescript-eslint/no-non-null-assertion
      useExternalAuthToken: hostConfig.useExternalAuthToken!,
      enableCustomParentMessages: hostConfig.enableCustomParentMessages,
      blockErrorDialogs: hostConfig.blockErrorDialogs,
    })

    // This can be called again later from onHostConfigResp during reconciliation.
    // HostCommunicationManager.openHostCommunication is intentionally idempotent,
    // so repeated setAllowedOrigins calls only update config values.
    this.hostCommunicationMgr.setAllowedOrigins(appConfig)
    this.setAppConfig(appConfig)

    // Build LibConfig with only provided fields
    // Note: Window config does not support deprecated setAnonymousCrossOriginPropertyOnMediaElements.
    // Use resourceCrossOriginMode instead. The deprecated field is only supported via endpoint.
    const libConfig: LibConfig = includeIfDefined<LibConfig>({
      mapboxToken: hostConfig.mapboxToken,
      disableFullscreenMode: hostConfig.disableFullscreenMode,
      enforceDownloadInNewTab: hostConfig.enforceDownloadInNewTab,
      resourceCrossOriginMode: hostConfig.resourceCrossOriginMode,
    })

    if (Object.keys(libConfig).length > 0) {
      this.setLibConfig(libConfig)
    }

    // Apply metrics config if provided
    if (hostConfig.metricsUrl !== undefined) {
      this.metricsMgr.setMetricsConfig(hostConfig.metricsUrl)
    }
  }

  initializeConnectionManager(): void {
    this.isInitializingConnectionManager = true

    this.applyInitialHostConfig()

    const connectionManagerProps: ConnectionManagerProps = {
      getLastSessionId: () => this.sessionInfo.last?.sessionId,
      endpoints: this.endpoints,
      onMessage: this.handleMessage,
      onConnectionError: this.handleConnectionError,
      connectionStateChanged: this.handleConnectionStateChanged,
      claimHostAuthToken: this.hostCommunicationMgr.claimAuthToken,
      resetHostAuthToken: this.hostCommunicationMgr.resetAuthToken,
      sendClientError: (
        error: string | number,
        message: string,
        source: string
      ) => {
        this.hostCommunicationMgr.sendMessageToHost({
          type: "CLIENT_ERROR",
          component: "Websocket Connection",
          error,
          message,
          source,
        })
      },
      onHostConfigResp: (response: IHostConfigProperties) => {
        // Reconcile window config values with endpoint response.
        // All provided window config values take precedence over endpoint values:
        // AppConfig: allowedOrigins, useExternalAuthToken, enableCustomParentMessages, blockErrorDialogs
        // LibConfig: mapboxToken, disableFullscreenMode, enforceDownloadInNewTab, resourceCrossOriginMode
        // MetricsConfig: metricsUrl
        const reconciledConfig = reconcileHostConfigValues(
          StreamlitConfig.HOST_CONFIG,
          response
        )

        const {
          allowedOrigins,
          useExternalAuthToken,
          disableFullscreenMode,
          enableCustomParentMessages,
          mapboxToken,
          enforceDownloadInNewTab,
          metricsUrl,
          blockErrorDialogs,
          setAnonymousCrossOriginPropertyOnMediaElements,
          resourceCrossOriginMode,
        } = reconciledConfig

        const appConfig: AppConfig = {
          allowedOrigins,
          useExternalAuthToken,
          enableCustomParentMessages,
          blockErrorDialogs,
        }

        const libConfig: LibConfig = {
          mapboxToken,
          disableFullscreenMode,
          enforceDownloadInNewTab,
          // Use resourceCrossOriginMode if provided, otherwise fall back to
          // deprecated setAnonymousCrossOriginPropertyOnMediaElements (if true, use "anonymous")
          resourceCrossOriginMode:
            resourceCrossOriginMode ??
            (setAnonymousCrossOriginPropertyOnMediaElements === true
              ? "anonymous"
              : undefined),
        }

        // Set the metrics configuration:
        this.metricsMgr.setMetricsConfig(metricsUrl)
        // Set the allowed origins configuration for the host communication.
        // This is called even in bypass mode where applyInitialHostConfig may have
        // already called setAllowedOrigins. HostCommunicationManager handles this
        // safely by making openHostCommunication idempotent.
        this.hostCommunicationMgr.setAllowedOrigins(appConfig)
        // Set the streamlit-app specific config settings in AppContext:
        this.setAppConfig(appConfig)
        // Set the streamlit-lib specific config settings in LibConfigContext:
        this.setLibConfig(libConfig)
      },
    }
    this.connectionManager =
      this.props.createConnectionManager?.(connectionManagerProps) ??
      new ConnectionManager(connectionManagerProps)

    this.isInitializingConnectionManager = false
  }

  override componentDidMount(): void {
    // Initialize connection manager here, to avoid
    // "Can't call setState on a component that is not yet mounted." error.
    this.initializeConnectionManager()

    mark(this.state.scriptRunState)
    this.hostCommunicationMgr.sendMessageToHost({
      type: "SCRIPT_RUN_STATE_CHANGED",
      scriptRunState: this.state.scriptRunState,
    })

    if (isScrollingHidden()) {
      document.body.classList.add("embedded")
    }

    // Iframe resizer allows parent pages to get the height of the iframe
    // contents. The parent page can then reset the height to match and
    // avoid unnecessary scrollbars or large embeddings
    if (isInChildFrame()) {
      window.iFrameResizer = {
        heightCalculationMethod: () => {
          const taggedEls = document.querySelectorAll("[data-iframe-height]")
          // Use ceil to avoid fractional pixels creating scrollbars.
          const lowestBounds = Array.from(taggedEls).map(el =>
            // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Existing usage
            Math.ceil(el.getBoundingClientRect().bottom)
          )

          // The higher the value, the further down the page it is.
          // Use maximum value to get the lowest of all tagged elements.
          return Math.max(0, ...lowestBounds)
        },
      }

      // @ts-expect-error - iframe-resizer contentWindow path has no type declarations
      void import("iframe-resizer/js/iframeResizer.contentWindow")
    }

    this.hostCommunicationMgr.sendMessageToHost({
      type: "SET_THEME_CONFIG",
      themeInfo: toExportedTheme(this.props.theme.activeTheme.emotion),
    })

    this.metricsMgr.enqueue("viewReport")

    window.addEventListener("popstate", this.onHistoryChange, false)
  }

  override componentDidUpdate(
    _prevProps: Readonly<Props>,
    prevState: Readonly<State>
  ): void {
    // @ts-expect-error - prerenderReady flag is missing from Window
    if (window.prerenderReady === false && this.isAppInReadyState(prevState)) {
      // @ts-expect-error - prerenderReady flag is missing from Window
      window.prerenderReady = true
    }
    // Drop the cached tree once the page switch settles so old nodes aren't retained.
    if (
      this.state.pendingPageScriptHash === null &&
      this.pendingPageElementsCache !== null
    ) {
      this.pendingPageElementsCache = null
    }
    if (this.state.scriptRunState !== prevState.scriptRunState) {
      mark(this.state.scriptRunState)

      if (this.state.scriptRunState === ScriptRunState.NOT_RUNNING) {
        try {
          measure(
            "script-run-cycle",
            ScriptRunState.RUNNING,
            ScriptRunState.NOT_RUNNING
          )
        } catch {
          // It's okay if this fails, the `measure` call is for debugging/profiling
        }
      }

      this.hostCommunicationMgr.sendMessageToHost({
        type: "SCRIPT_RUN_STATE_CHANGED",
        scriptRunState: this.state.scriptRunState,
      })
    }
  }

  override componentWillUnmount(): void {
    this.cleanupAutoReruns()

    // Needing to disconnect our connection manager + websocket connection is
    // only needed here to handle the case in dev mode where react hot-reloads
    // the client as a result of a source code change. In this scenario, the
    // previous websocket connection is still connected, and the client and
    // server end up in a reconnect loop because the server rejects attempts to
    // connect to an already-connected session.
    //
    // This situation doesn't exist outside of dev mode because the whole App
    // unmounting is either a page refresh or the browser tab closing.
    //
    // The optional chaining on connectionManager is needed to make typescript
    // happy since connectionManager's type is `ConnectionManager | null`,
    // but at this point it should always be set.
    this.connectionManager?.disconnect()

    this.hostCommunicationMgr.closeHostCommunication()

    window.removeEventListener("popstate", this.onHistoryChange, false)
  }

  /**
   * Checks whether to show error dialog or send error info
   * to be handled by the host.
   */
  maybeShowErrorDialog(
    newDialog: WarningProps | ConnectionErrorProps | ScriptCompileErrorProps,
    errorMsg: string
  ): void {
    // Show dialog only if blockErrorDialogs host config is false
    const { blockErrorDialogs } = this.state.appConfig
    if (blockErrorDialogs !== true) {
      this.openDialog(newDialog)
    }

    const isScriptCompileError =
      newDialog.type === DialogType.SCRIPT_COMPILE_ERROR
    // script compile error has no title
    const error = isScriptCompileError ? newDialog.type : newDialog.title

    // Send error info to host via postMessage
    this.hostCommunicationMgr.sendMessageToHost({
      type: "CLIENT_ERROR_DIALOG",
      error,
      message: errorMsg,
    })
  }

  showError(
    title: string,
    errorDetails: ErrorDetails,
    dialogType:
      | DialogType.WARNING
      | DialogType.CONNECTION_ERROR = DialogType.WARNING
  ): void {
    LOG.error(errorDetails.message)

    const newDialog: WarningProps | ConnectionErrorProps = {
      type: dialogType,
      title,
      msg: (
        <DialogErrorMessage
          message={errorDetails.message}
          codeBlock={errorDetails.codeBlock}
        />
      ),
      onClose: () => {},
    }
    this.maybeShowErrorDialog(newDialog, errorDetails.message)
  }

  showDeployError = (
    title: string,
    errorNode: ReactNode,
    onContinue?: () => void
  ): void => {
    const newDialog: DialogProps = {
      type: DialogType.DEPLOY_ERROR,
      title,
      msg: errorNode,
      onContinue,
      onClose: () => {},
      onTryAgain: this.sendLoadGitInfoBackMsg,
    }
    this.openDialog(newDialog)
  }

  /**
   * Checks if the code version from the backend is different than the frontend
   */
  private hasStreamlitVersionChanged(initializeMsg: Initialize): boolean {
    let currentStreamlitVersion: string | undefined = undefined

    if (
      StreamlitConfig.ENABLE_RELOAD_BASED_ON_HARDCODED_STREAMLIT_VERSION ===
      true
    ) {
      currentStreamlitVersion = PACKAGE_METADATA.version
    } else if (this.sessionInfo.isSet) {
      currentStreamlitVersion = this.sessionInfo.current.streamlitVersion
    }

    if (currentStreamlitVersion) {
      const { environmentInfo } = initializeMsg

      if (
        notNullOrUndefined(environmentInfo) &&
        notNullOrUndefined(environmentInfo.streamlitVersion)
      ) {
        return currentStreamlitVersion !== environmentInfo.streamlitVersion
      }
    }

    return false
  }

  /**
   * Handles theme changes from host communication.
   */
  handleThemeMessage = (
    themeName?: PresetThemeName,
    theme?: CustomThemeConfig.$Properties
  ): void => {
    const [, lightTheme, darkTheme] = createPresetThemes()
    const isUsingPresetTheme = isPresetTheme(this.props.theme.activeTheme)

    if (themeName === lightTheme.name && isUsingPresetTheme) {
      this.props.theme.setTheme(lightTheme)
    } else if (themeName === darkTheme.name && isUsingPresetTheme) {
      this.props.theme.setTheme(darkTheme)
    } else if (theme) {
      this.props.theme.setImportedTheme(theme)
    }
  }
  /**
   * Called by ConnectionManager when our connection state changes
   */
  handleConnectionStateChanged = (newState: ConnectionState): void => {
    LOG.info(
      `Connection state changed from ${this.state.connectionState} to ${newState}`
    )

    if (newState === ConnectionState.CONNECTED) {
      LOG.info("Reconnected to server.")
      // Reset the connection error dismissed state when we reconnect
      if (this.state.connectionErrorDismissed) {
        this.setState({ connectionErrorDismissed: false })
      }

      // We request a script rerun if:
      //   1. this is the first time we establish a websocket connection to the
      //      server, or
      //   2. our last script run attempt was interrupted by the websocket
      //      connection dropping, or
      //   3. the host explicitly requested a reconnect (we trigger scriptRunState to be RERUN_REQUESTED)
      //   4. there is an indication that the script is using fragments (fragments in last run or auto-rerun),
      //      which might need a rerun to be reinitialized if a new app session got created.
      //   5. page auto-rerun (`st.set_page_config(run_every=...)`) was suspended by a run that hasn't
      //      finished yet, or a user fragment rerun was in flight while it was active.

      const lastRunWasInterrupted =
        this.state.scriptRunState === ScriptRunState.RUNNING
      const wasRerunRequested =
        this.state.scriptRunState === ScriptRunState.RERUN_REQUESTED

      if (
        !this.sessionInfo.last ||
        lastRunWasInterrupted ||
        wasRerunRequested ||
        // Script is using fragments (fragments in last run or
        // fragment auto-reruns configured):
        this.state.fragmentIdsThisRun.length > 0 ||
        this.autoRerunIntervals.size > 0 ||
        // A page auto-rerun was suspended before script completion, or a user
        // fragment rerun was in flight while page auto-rerun is active:
        this.suspendedPageAutoRerunSeconds !== null ||
        (this.pageAutoRerun !== null && this.hasInFlightUserFragmentRerun())
      ) {
        LOG.info("Requesting a script run.")
        this.widgetMgr.sendUpdateWidgetsMessage(undefined)
        this.setState({ dialog: null })
      } else if (this.state.dialog?.type === DialogType.CONNECTION_ERROR) {
        // Rescind the "Connection error" dialog if currently shown.
        this.setState({ dialog: null })
      }

      this.hostCommunicationMgr.sendMessageToHost({
        type: "WEBSOCKET_CONNECTED",
      })
    } else {
      // If we're starting from the CONNECTED state and going to any other
      // state, we must be disconnecting.
      if (this.state.connectionState === ConnectionState.CONNECTED) {
        this.hostCommunicationMgr.sendMessageToHost({
          type: "WEBSOCKET_DISCONNECTED",
          attemptingToReconnect:
            newState !== ConnectionState.DISCONNECTED_FOREVER,
        })
      }

      if (this.sessionInfo.isSet) {
        this.sessionInfo.disconnect()
      }

      // Clean up pending backend operation requests on disconnect
      this.backendOperationClient.cleanup()
    }

    // Drop any pending page switch on disconnect, and revert an optimistic
    // RERUN_REQUESTED so the restored page does not stay dimmed and reconnect
    // does not trigger a stale rerun for the old page.
    const updateConnectionState = (
      prevState: State
    ): Pick<
      State,
      "connectionState" | "pendingPageScriptHash" | "scriptRunState"
    > => {
      const isDroppingPendingPage =
        newState !== ConnectionState.CONNECTED &&
        prevState.pendingPageScriptHash !== null

      return {
        connectionState: newState,
        pendingPageScriptHash:
          newState === ConnectionState.CONNECTED
            ? prevState.pendingPageScriptHash
            : null,
        scriptRunState:
          isDroppingPendingPage &&
          prevState.scriptRunState === ScriptRunState.RERUN_REQUESTED
            ? ScriptRunState.NOT_RUNNING
            : prevState.scriptRunState,
      }
    }

    if (this.isInitializingConnectionManager) {
      // If we use `flushSync` while the component is mounting, we will see a warning about
      // "Warning: flushSync was called from inside a lifecycle method."
      // The setState will be applied in the expected render cycle in this case.
      this.setState(updateConnectionState)
    } else {
      /* eslint-disable-next-line @eslint-react/dom-no-flush-sync --
       * We are using `flushSync` here because there is code that expects every
       * state to be observed. With React batched updates, it is possible that
       * multiple `connectionState` changes are applied in 1 render cycle, leading
       * to the last state change being the only one observed. Utilizing
       * `flushSync` ensures that we apply every state change.
       */
      flushSync(() => {
        this.setState(updateConnectionState)
      })
    }
  }

  handleGitInfoChanged = (gitInfo: GitInfo.$Properties): void => {
    this.setState({
      gitInfo,
    })
  }

  handleCustomParentMessage = (parentMessage: ParentMessage): void => {
    if (this.state.appConfig.enableCustomParentMessages === true) {
      this.hostCommunicationMgr.sendMessageToHost({
        type: "CUSTOM_PARENT_MESSAGE",
        message: parentMessage.message,
      })
    } else {
      LOG.error(
        "Sending messages to the host is disabled in line with the platform policy."
      )
    }
  }

  /**
   * Callback when we get a message from the server.
   */
  handleMessage = (msgProto: ForwardMsg, size?: ReceivedMessageSize): void => {
    this.receivedMessagesTracker.recordMessage(msgProto, size)

    // We don't have an immutableProto here, so we can't use
    // the dispatchOneOf helper

    const dispatchProto = (
      obj: ForwardMsg,
      name: string,
      // eslint-disable-next-line @typescript-eslint/no-explicit-any -- TODO: Replace 'any' with a more specific type.
      funcs: Record<string, (value: any) => void>
    ): void => {
      const whichOne = (obj as unknown as Record<string, unknown>)[
        name
      ] as string
      if (whichOne in funcs) {
        return funcs[whichOne](
          (obj as unknown as Record<string, unknown>)[whichOne]
        )
      }
      throw new Error(`Cannot handle ${name} "${whichOne}".`)
    }
    try {
      dispatchProto(msgProto, "type", {
        newSession: (newSessionMsg: NewSession) =>
          this.handleNewSession(
            newSessionMsg,
            msgProto.metadata as ForwardMsgMetadata
          ),
        sessionStatusChanged: (msg: SessionStatus) =>
          this.handleSessionStatusChanged(msg),
        sessionEvent: (evtMsg: SessionEvent) =>
          this.handleSessionEvent(evtMsg),
        delta: (deltaMsg: Delta) =>
          this.handleDeltaMsg(
            deltaMsg,
            msgProto.metadata as ForwardMsgMetadata | null | undefined,
            msgProto.hash
          ),
        pageConfigChanged: (pageConfig: PageConfig) =>
          this.handlePageConfigChanged(pageConfig),
        pageInfoChanged: (pageInfo: PageInfo) =>
          this.handlePageInfoChanged(pageInfo),
        pageNotFound: (pageNotFound: PageNotFound) =>
          this.handlePageNotFound(pageNotFound),
        gitInfoChanged: (gitInfo: GitInfo) =>
          this.handleGitInfoChanged(gitInfo),
        scriptFinished: (status: ForwardMsg.ScriptFinishedStatus) =>
          this.handleScriptFinished(
            status,
            msgProto.metadata as ForwardMsgMetadata
          ),
        pageProfile: (pageProfile: PageProfile) =>
          this.handlePageProfileMsg(pageProfile),
        autoRerun: (autoRerun: AutoRerun) => this.handleAutoRerun(autoRerun),
        stopAutoRerun: (stopAutoRerun: StopAutoRerun) =>
          this.handleStopAutoRerun(stopAutoRerun),
        fileUrlsResponse: (fileURLsResponse: FileURLsResponse) =>
          this.uploadClient.onFileURLsResponse(fileURLsResponse),
        parentMessage: (parentMessage: ParentMessage) =>
          this.handleCustomParentMessage(parentMessage),
        logo: (logo: Logo) =>
          this.handleLogo(logo, msgProto.metadata as ForwardMsgMetadata),
        navigation: (navigation: Navigation) =>
          this.handleNavigation(navigation),
        authRedirect: (authRedirect: AuthRedirect) => {
          if (isInChildFrame()) {
            this.hostCommunicationMgr.sendMessageToSameOriginHost({
              type: "REDIRECT_TO_URL",
              url: authRedirect.url,
            })
          } else {
            window.location.href = authRedirect.url
          }
        },
        heartbeatAck: () => this.handleHeartbeatAck(),
        backendOperationResponse: (response: BackendOperationResponse) =>
          this.backendOperationClient.onResponse(response),
      })
    } catch (e) {
      const err = ensureError(e)
      LOG.error(err)
      this.showError("Bad message format", { message: err.message })
    }
  }

  handleLogo = (logo: Logo, metadata: ForwardMsgMetadata): void => {
    this.setState(prevState => {
      return {
        elements: prevState.elements.appRootWithLogo(logo, {
          // Pass the current page & run ID for cleanup
          activeScriptHash: metadata.activeScriptHash,
          scriptRunId: prevState.scriptRunId,
        }),
      }
    })
  }

  handlePageConfigChanged = (pageConfig: PageConfig): void => {
    const {
      title,
      favicon,
      layout,
      initialSidebarState,
      initialSidebarWidth,
      menuItems,
      runEvery,
    } = pageConfig

    this.appNavigation.handlePageConfigChanged(pageConfig)

    if (notNullOrUndefined(runEvery) && this.pageAutoRerunRunId !== null) {
      this.pendingPageAutoRerunSeconds = runEvery
    }

    if (title) {
      this.hostCommunicationMgr.sendMessageToHost({
        type: "SET_PAGE_TITLE",
        title,
      })

      document.title = title
    }

    if (favicon) {
      this.onPageIconChanged(favicon)
    }

    // Only change layout/sidebar when the page config has changed.
    // This preserves the user's previous choice/default, and prevents extra re-renders.
    if (
      layout !== this.state.layout &&
      layout !== PageConfig.Layout.LAYOUT_UNSET
    ) {
      this.setState((prevState: State) => ({
        layout,
        userSettings: {
          ...prevState.userSettings,
          wideMode: layout === PageConfig.Layout.WIDE,
        },
      }))
    }

    if (
      initialSidebarState !== this.state.initialSidebarState &&
      initialSidebarState !== PageConfig.SidebarState.SIDEBAR_UNSET
    ) {
      this.setState(() => ({
        initialSidebarState,
      }))
    }

    // Extract pixelWidth from SidebarWidthConfig message
    const sidebarWidthPixels =
      initialSidebarWidth?.pixelWidth !== undefined
        ? initialSidebarWidth.pixelWidth
        : undefined

    if (
      notNullOrUndefined(sidebarWidthPixels) &&
      sidebarWidthPixels !== this.state.initialSidebarWidth
    ) {
      this.setState(() => ({
        initialSidebarWidth: sidebarWidthPixels,
      }))
    }

    // Check if menu items defined to prevent unnecessary state updates.
    if (menuItems) {
      // Now that we allow multiple set page config calls, menu items are additive
      // for behavior consistency with other page config properties.
      this.setState((prevState: State) => {
        if (menuItems.clearAboutMd === true) {
          menuItems.aboutSectionMd = ""
        }
        return {
          menuItems: { ...prevState.menuItems, ...menuItems },
        }
      })
    }
  }

  /** Update local query-param state and notify the host. */
  syncQueryParams = (queryString: string): void => {
    this.latestQueryParams = queryString
    this.setState({ queryParams: queryString })

    this.hostCommunicationMgr.sendMessageToHost({
      type: "SET_QUERY_PARAM",
      queryParams: queryString ? `?${queryString}` : "",
    })
  }

  handlePageInfoChanged = (pageInfo: PageInfo): void => {
    this.applyQueryStringToUrl(pageInfo.queryString)
  }

  /**
   * Writes the query string to the address bar, local state, and the host.
   *
   * Skips the history API when the query string is unchanged, and uses
   * replaceState instead of pushState during a history-navigation rerun.
   */
  applyQueryStringToUrl = (queryString: string): void => {
    const targetUrl =
      document.location.pathname + (queryString ? `?${queryString}` : "")
    const currentSearch = normalizeQueryString(document.location.search)

    // `pushState` always adds a history entry, even when the URL does not
    // change, so a rerun that sets the same query params would fill the back
    // stack. The frontend still updates React state and notifies the host so
    // embedded apps stay in sync.
    if (queryString !== currentSearch) {
      if (this.historyNavigationEpoch !== null) {
        // Replace the current history entry while a Back/Forward rerun is still
        // running, so repeated PageInfo messages do not add back-stack entries.
        // A same-page `st.page_link` clicked in that window replaces the restored
        // entry instead of pushing a new one.
        window.history.replaceState({}, "", targetUrl)
      } else {
        window.history.pushState({}, "", targetUrl)
      }
    }

    this.syncQueryParams(queryString)
  }

  onPageNotFound = (pageName?: string): void => {
    const errMsg = pageName
      ? `You have requested page /${pageName}, but no corresponding file was found in the app's pages/ directory`
      : "The page that you have requested does not seem to exist"
    this.showError("Page not found", {
      message: `${errMsg}. Running the app's main page.`,
    })
  }

  handlePageNotFound = (pageNotFound: PageNotFound): void => {
    const { pageName } = pageNotFound
    this.setState({ pendingPageScriptHash: null })
    this.maybeSetState(this.appNavigation.handlePageNotFound(pageName))
  }

  onPageIconChanged = (iconUrl: string): void => {
    handleFavicon(
      iconUrl,
      this.hostCommunicationMgr.sendMessageToHost,
      this.endpoints
    )
  }

  handleNavigation = (navigation: Navigation): void => {
    this.setState({ navigationPosition: navigation.position })
    this.maybeSetState(this.appNavigation.handleNavigation(navigation))
  }

  handlePageProfileMsg = (pageProfile: PageProfile): void => {
    const pageProfileObj = PageProfile.toObject(pageProfile)
    const browserInfo = getBrowserInfo()

    this.metricsMgr.enqueue("pageProfile", {
      ...pageProfileObj,
      isFragmentRun: Boolean(pageProfileObj.isFragmentRun),
      numPages: this.state.appPages.length,
      pageScriptHash: this.state.currentPageScriptHash,
      activeTheme: this.props.theme.activeTheme.name,
      totalLoadTime: Math.round(
        (performance.now() - this.state.latestRunTime) * 1000
      ),
      browserInfo,
      receivedMessages: this.receivedMessagesTracker.getRunTotals(),
      isEmbed: isInChildFrame(),
      embedOptions: getEmbedOptions(),
      isOembed: this.isLoadedViaOembed,
      pageUrlLength: window.location.href.length,
    })
  }

  handleAutoRerun = (autoRerun: AutoRerun): void => {
    const { fragmentId } = autoRerun

    // Auto-reruns are always scoped to a fragment, so we expect a non-empty
    // fragment id. Guard against an empty id (which protobuf produces when the
    // field is unset): using it as a map key would collide, so a second empty-id
    // registration would silently cancel the first. Skip it instead.
    if (!fragmentId) {
      LOG.warn("Ignoring auto-rerun message without a fragment id.")
      return
    }

    this.armFragmentAutoRerun(fragmentId, autoRerun.interval)
  }

  /**
   * Start the auto-rerun timer of a `run_every` fragment, unless one with the
   * same interval is already running.
   */
  private armFragmentAutoRerun(fragmentId: string, interval: number): void {
    // A `run_every` fragment re-registers its auto-rerun every time an ancestor
    // re-renders it (a fragment-only rerun doesn't reset timers). If a timer for
    // this fragment is already running with the same interval, leave it alone:
    // restarting it would reset the countdown, so ancestor reruns firing more
    // often than `run_every` could delay or starve the fragment's auto-rerun.
    // We only (re)start the timer when there isn't one yet or the interval
    // changed, which also avoids stacking duplicate intervals.
    if (this.autoRerunIntervals.get(fragmentId)?.interval === interval) {
      return
    }

    this.clearAutoRerunInterval(fragmentId)

    const timer = setInterval(() => {
      this.widgetMgr.sendUpdateWidgetsMessage(fragmentId, true)
    }, interval * 1000)

    this.autoRerunIntervals.set(fragmentId, { timer, interval })
  }

  /**
   * Handler for ForwardMsg.stopAutoRerun messages. The server sends this when
   * it evicts fragments (e.g. a nested ``run_every`` fragment whose ancestor
   * stopped rendering it), so we cancel their pending auto-rerun timers.
   */
  handleStopAutoRerun = (stopAutoRerun: StopAutoRerun): void => {
    stopAutoRerun.fragmentIds.forEach(fragmentId => {
      this.clearAutoRerunInterval(fragmentId)
      this.pendingUserFragmentIds.delete(fragmentId)
    })
  }

  /**
   * Handler for ForwardMsg.sessionStatusChanged messages
   * @param statusChangeProto a SessionStatus protobuf
   */
  handleSessionStatusChanged = (statusChangeProto: SessionStatus): void => {
    this.setState((prevState: State) => {
      // Determine our new ScriptRunState
      let { scriptRunState, pendingPageScriptHash } = prevState
      let { dialog } = prevState

      if (
        statusChangeProto.scriptIsRunning &&
        prevState.scriptRunState !== ScriptRunState.STOP_REQUESTED
      ) {
        // If the script is running, we change our ScriptRunState only
        // if we don't have a pending stop request
        scriptRunState = ScriptRunState.RUNNING

        // If the scriptCompileError dialog is open and the script starts
        // running, close it.
        if (
          notNullOrUndefined(dialog) &&
          dialog.type === DialogType.SCRIPT_COMPILE_ERROR
        ) {
          dialog = undefined
        }
      } else if (
        !statusChangeProto.scriptIsRunning &&
        prevState.scriptRunState !== ScriptRunState.RERUN_REQUESTED &&
        prevState.scriptRunState !== ScriptRunState.COMPILATION_ERROR
      ) {
        // If the script is not running, we change our ScriptRunState only
        // if we don't have a pending rerun request, and we don't have
        // a script compilation failure
        scriptRunState = ScriptRunState.NOT_RUNNING
        // Clear a pending switch only on an explicit stop. Idle status from an
        // in-flight previous run can arrive before the destination's NewSession
        // and must not flash the old page back.
        if (prevState.scriptRunState === ScriptRunState.STOP_REQUESTED) {
          pendingPageScriptHash = null
        }
      }

      return {
        userSettings: {
          ...prevState.userSettings,
          runOnSave: Boolean(statusChangeProto.runOnSave),
        },
        dialog,
        scriptRunState,
        pendingPageScriptHash,
        // Reset scriptChangedOnDisk when script starts running
        scriptChangedOnDisk: statusChangeProto.scriptIsRunning
          ? false
          : prevState.scriptChangedOnDisk,
      }
    })
  }

  /**
   * Handler for ForwardMsg.sessionEvent messages
   * @param sessionEvent a SessionEvent protobuf
   */
  handleSessionEvent = (sessionEvent: SessionEvent): void => {
    this.sessionEventDispatcher.handleSessionEventMsg(sessionEvent)
    if (sessionEvent.type === "scriptCompilationException") {
      this.setState({
        scriptRunState: ScriptRunState.COMPILATION_ERROR,
        pendingPageScriptHash: null,
      })
      const newDialog: DialogProps = {
        type: DialogType.SCRIPT_COMPILE_ERROR,
        exception: sessionEvent.scriptCompilationException,
        onClose: () => {},
      }
      this.maybeShowErrorDialog(
        newDialog,
        sessionEvent.scriptCompilationException?.message ?? "No message"
      )
    } else if (sessionEvent.type === "scriptChangedOnDisk") {
      this.setState({ scriptChangedOnDisk: true })
    }
  }

  /**
   * Updates the page url if the page has changed
   * @param mainPageName the name of the main page
   * @param newPageName the name of the new page
   * @param isViewingMainPage whether the user is viewing the main page
   */
  maybeUpdatePageUrl = (
    mainPageName: string,
    newPageName: string,
    isViewingMainPage: boolean
  ): void => {
    // Browsers reject path changes on file: pages with a SecurityError.
    if (window.location.protocol === "file:") {
      return
    }

    const baseUriParts = this.getBaseUriParts()

    if (baseUriParts) {
      let pathname
      if (StreamlitConfig.MAIN_PAGE_BASE_URL) {
        pathname = parseUriIntoBaseParts(
          StreamlitConfig.MAIN_PAGE_BASE_URL
        ).pathname
      } else {
        pathname = baseUriParts.pathname
      }

      const prevPageNameInPath = extractPageNameFromPathName(
        document.location.pathname,
        pathname
      )
      const prevPageName =
        prevPageNameInPath === "" ? mainPageName : prevPageNameInPath
      // It is important to compare `newPageName` with the previous one encoded in the URL
      // to handle new session runs triggered by URL changes through the `onHistoryChange()` callback,
      // e.g. the case where the user clicks the back button.
      // See https://github.com/streamlit/streamlit/pull/6271#issuecomment-1465090690 for the discussion.
      if (prevPageName !== newPageName) {
        const pagePath = isViewingMainPage ? "" : newPageName
        const queryString =
          this.state.queryParams || preserveEmbedQueryParams()
        const qs = queryString ? `?${queryString}` : ""

        const basePathPrefix = pathname === "/" ? "" : pathname
        // A host may serve the app at "/foo" but not at "/foo/". Keep the main
        // page at the exact path if the page was loaded from there.
        const isBasePathExact =
          HTML_FILE_PATH_RE.test(basePathPrefix) ||
          this.initialPathname === basePathPrefix
        const pageSeparator = pagePath === "" && isBasePathExact ? "" : "/"

        const pageUrl = `${basePathPrefix}${pageSeparator}${pagePath}${qs}`

        window.history.pushState({}, "", pageUrl)
      }
    }
  }

  maybeSetState(stateUpdate: MaybeStateUpdate): void {
    if (stateUpdate) {
      const [newState, callback] = stateUpdate

      this.setState(newState as State, callback)
    }
  }

  /**
   * Handler for ForwardMsg.newSession messages. This runs on each rerun
   * @param newSessionProto a NewSession protobuf
   * @param metadata the ForwardMsg metadata, which carries the run identity
   */
  handleNewSession = (
    newSessionProto: NewSession,
    metadata?: ForwardMsgMetadata | null
  ): void => {
    const initialize = newSessionProto.initialize as Initialize

    if (this.hasStreamlitVersionChanged(initialize)) {
      window.location.reload()
      return
    }

    // Set this flag to indicate that we have received a NewSession message
    // after the latest rerun request:
    this.hasReceivedNewSession = true

    // NewSession is attributed to the latest BackMsg (rerunEpoch). Keep
    // history replaceState only when that BackMsg was history navigation;
    // otherwise end it so this run's PageInfo can pushState.
    if (this.historyNavigationEpoch !== this.rerunEpoch) {
      this.historyNavigationEpoch = null
    }

    // First, handle initialization logic. Each NewSession message has
    // initialization data. If this is the _first_ time we're receiving
    // the NewSession message (or the first time since disconnect), we
    // perform some one-time initialization.
    if (!this.sessionInfo.isSet || !this.sessionInfo.current.isConnected) {
      // We're not initialized (this is our first time, or we are reconnected)
      this.handleInitialization(newSessionProto)
    }

    const { appHash, currentPageScriptHash: prevPageScriptHash } = this.state
    const {
      name: scriptName,
      mainScriptPath,
      pageScriptHash: newPageScriptHash,
      mainScriptHash,
    } = newSessionProto
    const { scriptRunId, fragmentIds: fragmentIdsThisRun } =
      getNewSessionRunIdentity(metadata)

    if (!fragmentIdsThisRun.length) {
      // Keep suspendedPageAutoRerunSeconds across full-run NewSession until
      // the run finishes so disconnects before sessionStatusChanged recover
      // and keyed-fragment callback redirects can restore the timer.
      const suspendedInterval = this.suspendedPageAutoRerunSeconds
      // Save the fragment timer intervals until this run finishes, in case it
      // stops in its widget callbacks. Keep the copy that an interrupted full
      // run saved, because its NewSession already cleared those timers.
      const intervalsBeforeFullRun =
        this.autoRerunIntervalsBeforeFullRun ??
        (this.autoRerunIntervals.size > 0
          ? new Map(
              Array.from(
                this.autoRerunIntervals,
                ([fragmentId, { interval }]) => [fragmentId, interval] as const
              )
            )
          : null)
      // This is a normal rerun, remove all the auto reruns intervals
      this.cleanupAutoReruns()
      this.suspendedPageAutoRerunSeconds = suspendedInterval
      this.autoRerunIntervalsBeforeFullRun = intervalsBeforeFullRun
      this.pageAutoRerunRunId = scriptRunId

      const config = newSessionProto.config as Config
      const themeInput = newSessionProto.customTheme as
        | CustomThemeConfig
        | null
        | undefined

      this.processThemeInput(themeInput)
      const latestRunTime = performance.now()
      this.setState(prevState => ({
        allowRunOnSave: config.allowRunOnSave,
        hideTopBar: config.hideTopBar,
        toolbarMode: config.toolbarMode,
        showErrorLinks: config.showErrorLinks,
        disableDataExport: config.disableDataExport,
        latestRunTime,
        mainScriptHash,
        // If we're here, the fragmentIdsThisRun variable is always the
        // empty array.
        fragmentIdsThisRun,
        // Only the destination's NewSession (or the empty-hash NewSession sent
        // by AppSession.handle_backmsg_exception) ends a pending switch. A
        // NewSession for an earlier page may still be in flight and must not
        // restore the old page. This assumes default runner.fastReruns=true,
        // where the server replaces the running script rather than coalescing
        // an outgoing st.rerun() with the queued page change.
        pendingPageScriptHash:
          prevState.pendingPageScriptHash === newPageScriptHash ||
          newPageScriptHash === ""
            ? null
            : prevState.pendingPageScriptHash,
      }))
      this.maybeSetState(this.appNavigation.handleNewSession(newSessionProto))

      // Only set default favicon once per page load, and only if no custom icon has been set
      if (
        !this.appNavigation.hasSetDefaultFavicon &&
        !this.appNavigation.isPageIconSet
      ) {
        this.appNavigation.hasSetDefaultFavicon = true
        this.onPageIconChanged(`${import.meta.env.BASE_URL}favicon.png`)
      }
    } else {
      // Fragment-only reruns preserve an active page auto-rerun timer and any
      // unapplied pending value across an early-rerun fragment boundary
      // (e.g. set_page_config(run_every=None) followed by st.rerun(scope="fragment")).
      // Stay detached after a full rerun request or Stop, so a stale fragment
      // run or a fragment run after Stop cannot re-arm the timer before the
      // next full run.
      if (this.pageAutoRerunRunId !== null) {
        this.pageAutoRerunRunId = scriptRunId
      }
      // Track runs that match a pending user fragment rerun or an early-rerun
      // follow-up so page ticks defer until they finish. Check every ID
      // without short-circuiting so all coalesced fragment IDs are cleared.
      let matchedPendingUserFragment = false
      for (const fragmentId of fragmentIdsThisRun) {
        if (this.pendingUserFragmentIds.delete(fragmentId)) {
          matchedPendingUserFragment = true
        }
      }
      const wasFragmentFollowup = this.hasPendingFragmentFollowup
      this.hasPendingFragmentFollowup = false
      if (matchedPendingUserFragment || wasFragmentFollowup) {
        this.runningUserFragmentRunIds.add(scriptRunId)
      }
      this.setState({
        fragmentIdsThisRun,
        latestRunTime: performance.now(),
      })
    }

    const newSessionHash = hashString(
      this.sessionInfo.current.installationId + mainScriptPath
    )

    this.metricsMgr.setMetadata(this.state.deployedAppMetadata)
    this.metricsMgr.setAppHash(newSessionHash)

    this.metricsMgr.enqueue("updateReport")

    if (
      appHash === newSessionHash &&
      prevPageScriptHash === newPageScriptHash
    ) {
      this.setState(prevState => ({
        // Clear the transient nodes before executing everything else.
        elements: prevState.elements.clearTransientNodes(fragmentIdsThisRun),
        scriptRunId,
      }))
    } else {
      this.clearAppState(
        newSessionHash,
        scriptRunId,
        scriptName,
        mainScriptHash
      )
    }
  }

  /**
   * Performs initialization based on first connection and reconnection.
   * This is called from `handleNewSession`.
   */
  handleInitialization = (newSessionProto: NewSession): void => {
    const initialize = newSessionProto.initialize as Initialize
    const config = newSessionProto.config as Config

    this.sessionInfo.setCurrent(
      SessionInfo.propsFromNewSessionMessage(newSessionProto)
    )

    // eslint-disable-next-line @typescript-eslint/no-floating-promises -- TODO: Fix this
    this.metricsMgr.initialize({
      gatherUsageStats: config.gatherUsageStats,
      sendMessageToHost: this.hostCommunicationMgr.sendMessageToHost,
    })

    // Protobuf typing cannot handle complex types, so we need to cast to what
    // we know it should be
    this.handleSessionStatusChanged(initialize.sessionStatus as SessionStatus)

    // Show the framework "install skills" nudge when the server recommends it
    // (agent present, skills not installed, not headless, no server-side marker)
    // and we're on localhost, not embedded, not permanently dismissed, and not
    // snoozed. Require localStorage: it's where a snooze / "don't show again" is
    // remembered browser-side, so if it's unavailable we fail closed and skip
    // the nudge rather than show one the user can't make stick. Skip embedded
    // (?embed=true) apps: they're meant to be chromeless, so a CTA card pinned
    // over the host page's content is inappropriate (and the developer can't
    // act on it inside someone else's page anyway).
    // Store the server's recommendation so the in-error "install skills"
    // callout (a separate, non-dismissable surface) can gate on it every
    // render, independent of the one-shot toast-impression logic below.
    this.setState({
      recommendSkillsInstall: Boolean(initialize.recommendSkillsInstall),
    })

    if (
      initialize.recommendSkillsInstall &&
      isLocalhost() &&
      !isEmbed() &&
      localStorageAvailable() &&
      !isSkillsNudgeDismissed() &&
      !isSkillsNudgeSnoozed() &&
      // Don't re-raise the toast for an install this session already settled.
      // `skillsNudgeShown` below only stops a SECOND showing — a toast skipped
      // on first connect (snoozed) leaves it false, so a reconnect once the
      // snooze lapses would raise the toast even though the callout has since
      // installed, or tried and failed. Failure matters most: the errored
      // callout is exempt from the eligibility hide (an error report isn't a
      // transaction that finishes), so without this the toast would appear
      // beside it — offering the install that just failed, and breaking the
      // mutual exclusion the two surfaces otherwise keep.
      !this.state.skillsInstalledThisSession &&
      !this.state.skillsInstallFailedThisSession &&
      // `handleInitialization` re-runs on reconnect; show + log the impression
      // only once per page load so a reconnect can't enqueue a duplicate nudge
      // or inflate the funnel's numerator.
      !this.skillsNudgeShown
    ) {
      this.skillsNudgeShown = true
      this.setState({ showSkillsNudge: true })
      this.trackSkillsNudge("skillsNudgeShown", "toast")
    } else if (
      initialize.skillsNudgeSuppressedReason &&
      !this.skillsNudgeSuppressionReported &&
      !this.skillsNudgeShown
    ) {
      // The nudge was eligible server-side but the server withheld it — because
      // the browser isn't on a direct-loopback connection (Docker/VM/tunnel),
      // because a one-click install would only conflict, or because the
      // eligibility check itself failed. Record the reason once per page load so
      // suppression is measurable instead of silent, and so a reconnect can't
      // double-count it. Also skipped once the nudge HAS been shown, since the
      // funnel treats shown and suppressed as mutually exclusive per session.
      this.skillsNudgeSuppressionReported = true
      this.trackSkillsNudge(
        skillsNudgeSuppressedLabel(initialize.skillsNudgeSuppressedReason),
        "toast"
      )
    }
  }

  /**
   * Record a skills-nudge interaction for telemetry. Routed through the
   * existing ``menuClick`` event (like the deploy button), so it is only sent
   * when usage stats are enabled. ``surface`` attributes the event to the UI
   * that emitted it (the nudge ``toast`` vs the in-error ``errorCallout``) so
   * the shown → installed funnel can be sliced per surface.
   */
  private readonly trackSkillsNudge = (
    label: string,
    surface: "toast" | "errorCallout"
  ): void => {
    this.metricsMgr.enqueue("menuClick", { label, surface })
  }

  /** Install the bundled skills via a backend operation (no script rerun). */
  private readonly handleSkillsNudgeInstall = (
    surface: "toast" | "errorCallout"
  ): Promise<string | undefined> => {
    // Both surfaces can be on screen at once (the sticky callout slot lets them
    // transiently coexist), and each owns its own button. Hand a second clicker
    // the install already in flight rather than starting another: two concurrent
    // installs race on the same target tree, and the loser doesn't fail
    // cleanly — on the symlink path it falls back to a GLOBAL install into the
    // user's home dir that nobody asked for, and on the copy path it reports
    // "could not write" for skills that are in fact installed. No second
    // `skillsNudgeInstall` event either: it's one install, not two attempts.
    //
    // This covers one browser client. Two tabs still race, because the guard
    // that would have to stop that lives in the server's InstallSkillsHandler.
    //
    // `surface` is whoever STARTED the install, not whoever joined it, so a
    // joiner's click lands on the initiator's telemetry and confirmation. In the
    // one case that reaches this — callout starts, user then clicks the toast —
    // the toast is dismissed by the success below and the confirmation appears on
    // the callout. A slightly odd frame in an already-rare race; not worth
    // threading a second surface through for.
    if (this.inFlightSkillsInstall) {
      return this.inFlightSkillsInstall
    }
    this.trackSkillsNudge("skillsNudgeInstall", surface)
    const install = this.backendOperationClient
      .requestInstallSkills()
      .then(result => {
        // The server has re-detected the now-installed skills (it clears its
        // detection cache), so a later session won't recommend the nudge again
        // — no need to also write the permanent "don't show again" flag here,
        // which would conflate "installed" with a permanent opt-out. The card
        // shows its own success confirmation and auto-dismisses.
        this.trackSkillsNudge(
          skillsNudgeInstallSuccessLabel(result.fallbackReason),
          surface
        )
        // Within this session the server won't re-run detection, so suppress
        // any further install offer (notably the in-error callout, which can
        // recur on every error) now that skills are installed.
        this.setState(prevState => ({
          skillsInstalledThisSession: true,
          // An install from the in-error callout also clears the proactive
          // toast if it happens to be up — the two can transiently coexist via
          // the sticky callout slot — so it can't keep advertising an install
          // that just completed. A toast-surface install leaves showSkillsNudge
          // alone so the toast shows its own success confirmation before
          // self-dismissing via onClose.
          showSkillsNudge:
            surface === "errorCallout" ? false : prevState.showSkillsNudge,
        }))
        return result.detail ?? undefined
      })
      .catch((error: unknown) => {
        // A dropped or timed-out connection during a long install rejects the
        // request even though the server install may have completed. Count it
        // separately — not as a failure, which would over-count the funnel —
        // and surface a reassuring, retry-friendly message; re-install is
        // idempotent.
        if (isSkillsNudgeDroppedConnection(error)) {
          this.trackSkillsNudge("skillsNudgeInstallDropped", surface)
          throw new Error(SKILLS_NUDGE_DROPPED_MESSAGE)
        }
        // Append the server's machine-readable reason as a label suffix, and
        // count a safety-gate refusal under its own event rather than as a
        // failure. See skillsNudgeInstallFailureLabel.
        this.trackSkillsNudge(skillsNudgeInstallFailureLabel(error), surface)
        // Stop offering the install on NEW callouts for the rest of the session.
        // A failure here is a property of the machine (a blocked target, a
        // read-only dir), not of this error, so every later error would offer the
        // same doomed install — a fresh red box each time, none of them
        // dismissable. The callout already showing keeps its Retry, since a
        // non-idle callout ignores this gate. Deliberately NOT set for a dropped
        // connection above: that one really is worth retrying.
        this.setState({ skillsInstallFailedThisSession: true })
        // Re-throw so the card / callout renders its error state.
        throw error
      })
      // Clear the slot whatever the outcome, so a later Retry (or a genuinely
      // new install after a dropped connection) isn't handed a settled promise.
      .finally(() => {
        this.inFlightSkillsInstall = null
      })
    this.inFlightSkillsInstall = install
    return install
  }

  /** Toast's Install button — installs and tags telemetry with the toast surface. */
  private readonly handleToastInstall = (): Promise<string | undefined> => {
    return this.handleSkillsNudgeInstall("toast")
  }

  /**
   * In-error callout's Install button — installs and tags telemetry with the
   * errorCallout surface. Stable reference so the SkillsInstallContext value
   * doesn't change every render.
   */
  private readonly handleErrorCalloutInstall = (): Promise<
    string | undefined
  > => {
    return this.handleSkillsNudgeInstall("errorCallout")
  }

  /** Record the in-error callout's impression (tagged with the errorCallout surface). */
  private readonly handleErrorCalloutShown = (): void => {
    // Once per page load (see `errorCalloutShown`) so reruns that remount the
    // error box don't re-log the impression.
    if (this.errorCalloutShown) {
      return
    }
    this.errorCalloutShown = true
    this.trackSkillsNudge("skillsNudgeShown", "errorCallout")
  }

  /** Close (✕): snooze the nudge for ~24h. The card removes itself via onClose. */
  private readonly handleSkillsNudgeSnooze = (): void => {
    setSkillsNudgeSnoozed()
    this.trackSkillsNudge("skillsNudgeSnoozed", "toast")
  }

  /**
   * "Don't show again": dismiss permanently by writing both the browser
   * localStorage flag and the server-side marker, so it won't show again from
   * either signal. The card removes itself via onClose.
   */
  private readonly handleSkillsNudgeDontShowAgain = (): void => {
    setSkillsNudgeDismissed()
    // Best-effort durable suppression: the localStorage flag already suppresses
    // the nudge in this browser, so a failed marker write only means a fresh
    // browser could see it again — log it rather than failing the dismissal.
    this.backendOperationClient
      .requestDismissSkillsNudge()
      .catch((error: unknown) => {
        LOG.warn("Failed to persist skills nudge dismissal", error)
      })
    this.trackSkillsNudge("skillsNudgeDontShowAgain", "toast")
  }

  /**
   * Remove the nudge from view. Called by the nudge card after a snooze /
   * "Don't show again" and by its post-install auto-dismiss. Only toggles
   * visibility; the persistence (localStorage / server marker) is handled by
   * the snooze / don't-show-again / install handlers.
   */
  private readonly handleSkillsNudgeClose = (): void => {
    this.setState({ showSkillsNudge: false })
  }

  /**
   * Handler called when the history state changes, e.g. `popstate` event.
   */
  onHistoryChange = (): void => {
    const { currentPageScriptHash, queryParams } = this.state
    const targetAppPage = this.appNavigation.findPageByUrlPath(
      document.location.pathname
    )

    // Before Navigation metadata arrives, findPageByUrlPath returns null.
    // Fall back to the current page hash so query-only back/forward still reruns
    // instead of being ignored as unknown-page navigation.
    const pageScriptHash =
      targetAppPage?.pageScriptHash ?? currentPageScriptHash
    if (!pageScriptHash) {
      return
    }

    const hasAnchor = document.location.toString().includes("#")
    const isSamePage =
      isNullOrUndefined(targetAppPage) ||
      targetAppPage.pageScriptHash === currentPageScriptHash
    const queryString = normalizeQueryString(document.location.search)
    const stateQueryString = normalizeQueryString(queryParams)

    // Do not rerun for anchor-only navigation on the same page.
    if (hasAnchor && isSamePage && queryString === stateQueryString) {
      return
    }

    // After popstate the URL is the source of truth. Pass its query string
    // explicitly to onPageChange because syncQueryParams' setState has not
    // flushed yet, and preserve it across page changes.
    this.syncQueryParams(queryString)
    const preserveQueryParams = true
    const isHistoryNavigation = true
    this.onPageChange(
      pageScriptHash,
      queryString,
      preserveQueryParams,
      isHistoryNavigation
    )
  }

  /**
   * Both sets the given theme locally and sends it to the host.
   */
  setAndSendTheme = (themeConfig: ThemeConfig): void => {
    this.props.theme.setTheme(themeConfig)
    this.hostCommunicationMgr.sendMessageToHost({
      type: "SET_THEME_CONFIG",
      themeInfo: toExportedTheme(themeConfig.emotion),
    })
  }

  createThemeHash = (themeInput?: CustomThemeConfig | null): string => {
    if (!themeInput) {
      // If themeInput is null, then we didn't receive a custom theme for this
      // app from the server. We use a hardcoded string literal for the
      // themeHash in this case.
      return "hash_for_undefined_custom_theme"
    }

    // Convert to JSON and back to get a plain JS object without protobuf methods/metadata.
    // JSON.stringify automatically filters out functions and non-enumerable properties.
    // This ensures we hash only the actual theme data, not the protobuf object structure.
    const plainObject = JSON.parse(JSON.stringify(themeInput))

    // Recursively sort all keys (including nested objects like sidebar, light, dark)
    // to ensure consistent hashing regardless of key order
    const sorted = sortThemeInputKeys(plainObject)

    // Hash the sorted representation
    return hashString(JSON.stringify(sorted))
  }

  processThemeInput(themeInput: CustomThemeConfig | null | undefined): void {
    const themeHash = this.createThemeHash(themeInput)
    if (themeHash === this.state.themeHash) {
      return
    }
    this.setState({ themeHash })

    const usingCustomTheme = !isPresetTheme(this.props.theme.activeTheme)
    if (themeInput) {
      // createCustomThemes can return either 1 theme ("Custom Theme")
      // or 3 themes ("Custom Theme Light", "Custom Theme Dark", and "Custom Theme Auto")
      const customThemes = createCustomThemes(themeInput)

      // Add the new custom themes to the theme manager and remove the preset themes
      this.props.theme.addThemes(customThemes, { keepPresetThemes: false })

      const mappedTheme = getPreferredTheme(customThemes)
      if (mappedTheme) {
        // User has a mappable preference - apply the full server config
        // while preserving their light/dark selection
        this.setAndSendTheme(mappedTheme)
      } else {
        // No mappable preference - set to default custom theme
        // This handles cases where:
        // - No user preference exists (userPreference === null)
        // - User has a preset theme cached but custom themes are now available
        // - User has an old custom theme that no longer matches
        if (customThemes.length > 1) {
          // When Custom Theme Light & Custom Theme Dark present, we create an auto theme based
          // on the system preference and set this as the active theme
          const autoThemeIndex = customThemes.findIndex(
            theme => theme.name === CUSTOM_THEME_AUTO_NAME
          )
          this.setAndSendTheme(customThemes[autoThemeIndex])
        } else {
          // Set to singular Custom Theme
          this.setAndSendTheme(customThemes[0])
        }
      }
    } else {
      // Remove the custom theme menu option.
      this.props.theme.addThemes([])

      if (usingCustomTheme) {
        const presetThemes = [lightTheme, darkTheme]
        const mappedTheme = getPreferredTheme(presetThemes)

        if (mappedTheme) {
          // User had a custom theme preference that maps to a preset - preserve their choice
          this.setAndSendTheme(mappedTheme)
        } else {
          // Reset to the auto theme
          this.setAndSendTheme(createAutoTheme())
        }
      }
    }

    if (
      (themeInput?.fontFaces && themeInput.fontFaces.length > 0) ||
      (themeInput?.fontSources && themeInput.fontSources.length > 0)
    ) {
      // If font faces or font sources are provided, we need to set the imported
      // theme with the theme manager to make the fonts available.
      this.props.theme.setFonts(themeInput)
    }
  }

  /**
   * Handler for ForwardMsg.scriptFinished messages
   * @param status the ScriptFinishedStatus that the script finished with
   * @param metadata the ForwardMsg metadata, which carries the identity of the
   * run that finished and which of its fragments' output was delivered. A
   * later run may already have started by the time this message is handled,
   * so React state can't be used to name the finished run.
   */
  handleScriptFinished(
    status: ForwardMsg.ScriptFinishedStatus,
    metadata?: ForwardMsgMetadata | null
  ): void {
    // A finish without identity only comes from the stop AppSession sends
    // when handling a BackMsg exception. Later finishes, from the error run
    // and from the script that was still running, carry identity and do this
    // work. Widget completion, stale-node cleanup, and cache aging need the
    // finished run, so they are skipped here rather than guessed from React
    // state.
    const finishedRun = getFinishedRun(metadata)

    // Bump a monotonic counter and snapshot the fragment IDs of the run that
    // just finished, so widgets (e.g. ChatInput) can react to the completion of
    // the specific full-script or fragment run they triggered. This runs before
    // the status-conditional handling below on purpose: the counter must bump
    // for every attributed finish status (including FINISHED_WITH_COMPILE_ERROR)
    // so widgets re-enable even when a run ends with a compilation error.
    if (finishedRun) {
      this.setState(prevState => ({
        scriptRunFinishedSequence: prevState.scriptRunFinishedSequence + 1,
        // Widgets in a fragment whose output was dropped re-enable when that
        // fragment's own rerun finishes.
        scriptRunFinishedFragmentIds:
          finishedRun.cleanupFragmentIds ?? finishedRun.fragmentIds,
      }))
    }

    // Clear history replaceState only on a real finish for the latest
    // requested run. An interrupt (FINISHED_EARLY_FOR_RERUN) from an older
    // history run must not drop the flag for a newer history request that is
    // still pending.
    if (
      this.hasReceivedNewSession &&
      status !== ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN
    ) {
      this.historyNavigationEpoch = null
    }

    if (finishedRun) {
      const wasRunningUserFragment = this.runningUserFragmentRunIds.delete(
        finishedRun.scriptRunId
      )
      if (
        wasRunningUserFragment &&
        status === ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN
      ) {
        // Carry the deferral guard into the follow-up run triggered by
        // st.rerun(scope="fragment") or st.rerun("<fragment>") without assuming
        // the same fragment IDs run next.
        this.hasPendingFragmentFollowup = true
      }
    } else {
      // A finish without run identity (sent when the server handles a BackMsg
      // exception) cannot be matched to a specific run, so clear all guards.
      this.pendingUserFragmentIds.clear()
      this.runningUserFragmentRunIds.clear()
      this.hasPendingFragmentFollowup = false
    }

    // Restore or drop the fragment timers saved at the last full-app
    // NewSession:
    // - FINISHED_IN_CALLBACKS restores timers for fragments the callbacks did
    //   not redraw or re-register, because the scheduled run body did not run.
    // - FINISHED_EARLY_FOR_RERUN keeps them for the run that replaces it.
    // - Any other finish drops them.
    if (
      finishedRun &&
      status !== ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN
    ) {
      const intervalsBeforeFullRun = this.autoRerunIntervalsBeforeFullRun
      this.autoRerunIntervalsBeforeFullRun = null
      if (status === ForwardMsg.ScriptFinishedStatus.FINISHED_IN_CALLBACKS) {
        intervalsBeforeFullRun?.forEach((interval, fragmentId) => {
          // A timer a callback registered again keeps its new interval. A
          // fragment whose body ran in the callbacks without registering one
          // now has no run_every.
          if (
            !this.autoRerunIntervals.has(fragmentId) &&
            !finishedRun.fragmentIdsRunInCallbacks.includes(fragmentId)
          ) {
            this.armFragmentAutoRerun(fragmentId, interval)
          }
        })
      }
    }

    if (
      status === ForwardMsg.ScriptFinishedStatus.FINISHED_WITH_COMPILE_ERROR &&
      (finishedRun === undefined ||
        finishedRun.scriptRunId === this.pageAutoRerunRunId)
    ) {
      this.pendingPageAutoRerunSeconds = undefined
      this.suspendedPageAutoRerunSeconds = null
    }

    if (
      status === ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY ||
      status === ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN ||
      status ===
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY ||
      status === ForwardMsg.ScriptFinishedStatus.FINISHED_IN_CALLBACKS
    ) {
      // Notify subscribers on the next microtask so this finish handler can
      // return before widgets react to the completion of this run. Isolate
      // handler failures so one throw does not skip later handlers or surface
      // as an uncaught error.
      queueMicrotask(() => {
        this.state.scriptFinishedHandlers.forEach(handler => {
          try {
            handler()
          } catch (error) {
            LOG.error("Script finished handler failed", error)
          }
        })
      })

      const cleanupFragmentIds = finishedRun?.cleanupFragmentIds
      if (
        finishedRun &&
        cleanupFragmentIds &&
        (status === ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY ||
          status ===
            ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY)
      ) {
        // Clear any stale elements left over from the previous run.
        // We only do that for completed runs, not for runs that were finished early
        // due to reruns; this is to avoid flickering of elements where they disappear for
        // a moment and then are readded by a new session. After the new session finished,
        // leftover elements will be cleared after finished successfully.
        // We also don't do this if our script had a compilation error and didn't
        // finish successfully, or if the run stopped in its widget callbacks,
        // because nothing reran to replace the existing elements.
        // Skip a full-app cleanup once a later run has started (an error run
        // sent while this run was still executing, whose finish has already
        // cleaned up): it would drop that run's nodes. Fragment cleanup is
        // safe, because any later write restamps the blocks on its path.
        this.setState(
          ({ elements, scriptRunId }) => {
            if (
              finishedRun.fragmentIds.length === 0 &&
              scriptRunId !== finishedRun.scriptRunId
            ) {
              return null
            }
            return {
              elements: elements.clearStaleNodes(
                finishedRun.scriptRunId,
                cleanupFragmentIds,
                finishedRun.droppedFragmentIds
              ),
            }
          },
          () => {
            this.removeInactiveWidgetState()
          }
        )
      }

      if (
        finishedRun &&
        status === ForwardMsg.ScriptFinishedStatus.FINISHED_IN_CALLBACKS
      ) {
        this.cleanUpFragmentsRunInCallbacks(finishedRun)
      }

      // Tell the ConnectionManager to increment the message cache run
      // count. This expires old ForwardMsgs and removes those that no pending
      // rerun request can use. We expect the sessionInfo to be populated here,
      // but we have observed race conditions tied to a rerun occurring
      // before a NewSession message is processed. This issue should not
      // disrupt users and is not a critical need for the message cache
      if (
        cleanupFragmentIds &&
        this.connectionManager !== null &&
        status !== ForwardMsg.ScriptFinishedStatus.FINISHED_EARLY_FOR_RERUN &&
        // A run that stopped in its callbacks ages only the fragments that
        // ran in them; see cleanUpFragmentsRunInCallbacks.
        status !== ForwardMsg.ScriptFinishedStatus.FINISHED_IN_CALLBACKS &&
        this.sessionInfo.isSet
      ) {
        this.connectionManager.incrementMessageCacheRunCount(
          this.sessionInfo.current.maxCachedMessageAge,
          cleanupFragmentIds,
          finishedRun.rerunRequestId
        )
      }

      this.applyPendingPageAutoRerun(status, finishedRun)
    }
  }

  /*
   * Clear all elements from the state.
   */
  clearAppState(
    appHash: string,
    scriptRunId: string,
    scriptName: string,
    mainScriptHash: string
  ): void {
    this.setState(
      prevState => {
        const nextElements = this.appNavigation.clearPageElements(
          prevState.elements,
          mainScriptHash
        )

        return {
          scriptRunId,
          scriptName,
          appHash,
          elements: nextElements,
        }
      },
      () => {
        this.removeInactiveWidgetState()
      }
    )
  }

  /**
   * Remove widget and element state for items no longer present in the
   * current render tree. Called from setState callbacks where this.state
   * access is a false positive (the callback runs after the update is
   * committed). Converting App to a functional component would let us
   * use useEffect and remove this suppress entirely.
   */
  private removeInactiveWidgetState(): void {
    const { elements, blockIds } = this.state.elements.getActiveIds()
    const activeIds = new Set([
      ...Array.from(elements)
        .map(element => getElementId(element))
        .filter(notUndefined),
      ...blockIds,
    ])
    this.widgetMgr.removeInactive(activeIds)
  }

  /**
   * Clean up after a run that stopped in its widget callbacks. Nothing
   * reran, so the page keeps its elements, but fragments may have run in the
   * callbacks, such as the content of a dialog they opened. The server lists
   * them on the finish. As after a fragment run, those fragments drop the
   * elements they didn't draw again, so a reopened dialog doesn't keep
   * controls from its previous open, and their cached messages age.
   *
   * A callback of a fragment's widget stamps everything it writes with that
   * fragment's ID, such as a placeholder's new container. Those writes redraw
   * no fragment, so they must not clean up the fragment's other elements.
   *
   * Keep in sync with `AgentSessionClient` in
   * `lib/streamlit/runtime/agent/interaction.py` and `LocalScriptRunner` in
   * `lib/streamlit/testing/v1/local_script_runner.py`.
   */
  private cleanUpFragmentsRunInCallbacks(finishedRun: FinishedRun): void {
    const { scriptRunId, fragmentIdsRunInCallbacks: fragmentIds } = finishedRun
    if (fragmentIds.length === 0) {
      return
    }
    this.setState(
      ({ elements }) => ({
        elements: elements.clearStaleNodes(scriptRunId, fragmentIds),
      }),
      () => {
        this.removeInactiveWidgetState()
      }
    )
    if (this.connectionManager !== null && this.sessionInfo.isSet) {
      this.connectionManager.incrementMessageCacheRunCount(
        this.sessionInfo.current.maxCachedMessageAge,
        fragmentIds,
        finishedRun.rerunRequestId
      )
    }
  }

  /**
   * Opens a dialog with the specified state.
   */
  openDialog(dialogProps: DialogProps): void {
    this.setState({ dialog: dialogProps })
  }

  /**
   * Closes the upload dialog if it's open.
   */
  closeDialog = (): void => {
    // If we're closing a connection error dialog, mark it as dismissed
    if (this.state.dialog?.type === DialogType.CONNECTION_ERROR) {
      this.setState({
        dialog: undefined,
        connectionErrorDismissed: true,
      })
    } else {
      this.setState({ dialog: undefined })
    }
  }

  /**
   * Saves a UserSettings object.
   */
  saveSettings = (newSettings: UserSettings): void => {
    const { runOnSave: prevRunOnSave } = this.state.userSettings
    const { runOnSave } = newSettings

    this.setState({ userSettings: newSettings })

    if (prevRunOnSave !== runOnSave && this.isServerConnected()) {
      const backMsg = new BackMsg({ setRunOnSave: runOnSave })
      backMsg.type = "setRunOnSave"
      this.sendBackMsg(backMsg)
    }
  }

  handleRunOnSaveChange = (newRunOnSave: boolean): void => {
    this.saveSettings({
      ...this.state.userSettings,
      runOnSave: newRunOnSave,
    })
  }

  /**
   * Applies one delta to the element tree.
   *
   * Logs and drops a delta whose metadata has no usable delta path. A usable
   * path has at least a root container and an index within it. React runs the
   * setState updater after handleMessage's try/catch returns, so a throw from
   * applyDelta there would make React unmount the app.
   */
  handleDeltaMsg = (
    deltaMsg: Delta,
    metadataMsg: ForwardMsgMetadata | null | undefined,
    elementHash?: string
  ): void => {
    if (!metadataMsg || metadataMsg.deltaPath.length < 2) {
      LOG.error(
        `Dropping a ${deltaMsg.type} delta with a missing or invalid delta path.`
      )
      return
    }

    // A delta belongs to the run of the most recent new_session before it.
    // Reading scriptRunId from prevState (not this.state) keeps that true,
    // because React applies queued updaters in order.
    this.setState(prevState => ({
      elements: prevState.elements.applyDelta(
        prevState.scriptRunId,
        deltaMsg,
        metadataMsg,
        elementHash
      ),
    }))
  }

  /**
   * Test-only method used by e2e tests to test disabling widgets.
   */
  debugShutdownRuntime = (): void => {
    if (this.isServerConnected()) {
      const backMsg = new BackMsg({ debugShutdownRuntime: true })
      backMsg.type = "debugShutdownRuntime"
      this.sendBackMsg(backMsg)
    }
  }

  /**
   * Test-only method used by e2e tests to test reconnect behavior.
   */
  debugDisconnectWebsocket = (): void => {
    if (this.isServerConnected()) {
      const backMsg = new BackMsg({ debugDisconnectWebsocket: true })
      backMsg.type = "debugDisconnectWebsocket"
      this.sendBackMsg(backMsg)
    }
  }

  /**
   * Test-only method used by e2e tests to test fetching cached ForwardMsgs
   * from the server.
   */
  debugClearForwardMsgCache = (): void => {
    if (!isLocalhost()) {
      return
    }

    // It's not a problem that we're mucking around with private fields since
    // this is a test-only method anyway. A host's own connection manager may
    // not have them.
    const connectionManager =
      this.connectionManager as ConnectionManager | null
    // @ts-expect-error - test-only access to the private websocket message cache
    connectionManager?.websocketConnection?.cache.messages.clear()
  }

  /**
   * Clear all auto reruns that were registered. This should be called whenever
   * the content of the auto rerun function might not be valid anymore and could
   * lead to issues, e.g. when a new full app-rerun session is started or the active page changed.
   */
  cleanupAutoReruns = (): void => {
    this.autoRerunIntervals.forEach(({ timer }) => {
      clearInterval(timer)
    })
    this.autoRerunIntervals.clear()
    this.autoRerunIntervalsBeforeFullRun = null
    this.resetPageAutoRerunState()
  }

  /**
   * Clear the active page-level auto-rerun timer, pending/suspended intervals,
   * and user-fragment deferral guards, and detach from the current script run
   * so stale finishes cannot re-arm it.
   */
  private resetPageAutoRerunState(): void {
    this.clearPageAutoRerun()
    this.pendingPageAutoRerunSeconds = undefined
    this.pageAutoRerunRunId = null
    this.suspendedPageAutoRerunSeconds = null
    this.pendingUserFragmentIds.clear()
    this.runningUserFragmentRunIds.clear()
    this.hasPendingFragmentFollowup = false
  }

  /**
   * Returns whether a user-initiated fragment rerun is awaiting `NewSession`
   * or currently executing.
   */
  private hasInFlightUserFragmentRerun(): boolean {
    return (
      this.pendingUserFragmentIds.size > 0 ||
      this.runningUserFragmentRunIds.size > 0 ||
      this.hasPendingFragmentFollowup
    )
  }

  /**
   * Apply the last `run_every` value recorded via `PageConfig` once the
   * current run completes (an early fragment rerun leaves it pending for its
   * continuation). A full run omitting `run_every` clears the timer; a
   * fragment run, or a run that stopped in its widget callbacks, preserves
   * it, restores a suspended timer on redirect, and keeps the countdown when
   * reapplying the same interval.
   */
  private applyPendingPageAutoRerun(
    status: ForwardMsg.ScriptFinishedStatus,
    finishedRun: FinishedRun | undefined
  ): void {
    if (this.pageAutoRerunRunId === null) {
      return
    }

    const isFullRun =
      status === ForwardMsg.ScriptFinishedStatus.FINISHED_SUCCESSFULLY
    const skippedMainScript =
      status ===
        ForwardMsg.ScriptFinishedStatus.FINISHED_FRAGMENT_RUN_SUCCESSFULLY ||
      status === ForwardMsg.ScriptFinishedStatus.FINISHED_IN_CALLBACKS
    if (!isFullRun && !skippedMainScript) {
      return
    }

    // Ignore stale finishes once a newer run has started.
    // A finish without run identity (sent when the server handles a BackMsg
    // exception) cannot be stale-checked, so apply it.
    if (
      finishedRun !== undefined &&
      finishedRun.scriptRunId !== this.pageAutoRerunRunId
    ) {
      return
    }

    const suspendedInterval = this.suspendedPageAutoRerunSeconds
    this.suspendedPageAutoRerunSeconds = null

    const nextInterval = this.pendingPageAutoRerunSeconds
    this.pendingPageAutoRerunSeconds = undefined

    if (nextInterval === undefined) {
      // No call in this run passed `run_every`. A full run's `NewSession` has
      // already cleared the timer; clearing again covers a finish without run
      // identity. If a full rerun was redirected into a keyed fragment rerun
      // (e.g. a widget callback calling `st.rerun("charts")`) or stopped in
      // its callbacks, restore the timer that was suspended when the
      // interaction started.
      if (isFullRun) {
        this.clearPageAutoRerun()
      } else if (suspendedInterval !== null) {
        this.armPageAutoRerun(suspendedInterval)
      }
      return
    }

    if (nextInterval > 0) {
      // Preserve the active countdown when a fragment-only run reapplies the
      // same interval, so frequent fragment runs cannot starve the page timer.
      if (skippedMainScript && this.pageAutoRerun?.interval === nextInterval) {
        return
      }
      this.armPageAutoRerun(nextInterval)
    } else {
      this.clearPageAutoRerun()
    }
  }

  /**
   * Start (or replace) the page-level `run_every` interval timer.
   */
  private armPageAutoRerun(intervalSeconds: number): void {
    this.clearPageAutoRerun()

    const delayMs = Math.min(intervalSeconds * 1000, MAX_TIMER_DELAY_MS)
    // Use setInterval even though a sent tick immediately clears the timer via
    // sendRerunBackMsg: repeating lets skipped ticks (disconnected, open user
    // st.dialog, queued widget flush, or in-flight user fragment rerun) retry
    // on the next interval.
    const timer = setInterval(() => {
      if (
        !this.isServerConnected() ||
        hasOpenUserDialog() ||
        this.widgetMgr.hasPendingFlush() ||
        this.hasInFlightUserFragmentRerun()
      ) {
        return
      }
      this.widgetMgr.sendUpdateWidgetsMessage(undefined, true)
    }, delayMs)
    this.pageAutoRerun = { timer, interval: intervalSeconds }
  }

  /**
   * Clear the active page-level auto-rerun interval, if one exists.
   */
  private clearPageAutoRerun(): void {
    if (this.pageAutoRerun !== null) {
      clearInterval(this.pageAutoRerun.timer)
      this.pageAutoRerun = null
    }
  }

  /**
   * Clear the auto-rerun interval for a single fragment, if one exists.
   */
  private clearAutoRerunInterval(fragmentId: string): void {
    const existing = this.autoRerunIntervals.get(fragmentId)
    if (existing !== undefined) {
      clearInterval(existing.timer)
      this.autoRerunIntervals.delete(fragmentId)
    }
  }

  /**
   * Reruns the script.
   *
   * @param alwaysRunOnSave a boolean. If true, UserSettings.runOnSave
   * will be set to true, which will result in a request to the Server
   * to enable runOnSave for this session.
   */
  rerunScript = (alwaysRunOnSave = false): void => {
    this.closeDialog()

    if (!this.isServerConnected()) {
      LOG.error("Cannot rerun script when disconnected from server.")
      return
    }

    if (
      this.state.scriptRunState === ScriptRunState.RUNNING ||
      this.state.scriptRunState === ScriptRunState.RERUN_REQUESTED
    ) {
      // Don't queue up multiple rerunScript requests
      return
    }

    this.setState({ scriptRunState: ScriptRunState.RERUN_REQUESTED })

    // Note: `rerunScript` is incorrectly called in some places.
    // We can remove `=== true` after adding type information
    if (alwaysRunOnSave === true) {
      // Update our run-on-save setting *before* calling rerunScript.
      // The rerunScript message currently blocks all BackMsgs from
      // being processed until the script has completed executing.
      this.saveSettings({ ...this.state.userSettings, runOnSave: true })
    }

    // Trigger a full app rerun:
    this.widgetMgr.sendUpdateWidgetsMessage(undefined)
  }

  sendLoadGitInfoBackMsg = (): void => {
    if (!this.isServerConnected()) {
      LOG.error("Cannot load git information when disconnected from server.")
      return
    }

    this.sendBackMsg(
      new BackMsg({
        loadGitInfo: true,
      })
    )
  }

  onPageChange = (
    pageScriptHash: string,
    queryString?: string,
    preserveQueryParams?: boolean,
    isHistoryNavigation?: boolean
  ): void => {
    const {
      elements,
      mainScriptHash,
      currentPageScriptHash,
      pendingPageScriptHash,
    } = this.state

    // We are about to change the page, so clear all auto reruns
    // This also happens in handleNewSession, but it might be too late compared
    // to small interval values, which might trigger a rerun before the new
    // session message is processed
    this.cleanupAutoReruns()

    // We want to keep widget states for widgets that are still active
    // from the common script
    const nextPageElements = this.appNavigation.clearPageElements(
      elements,
      mainScriptHash
    )
    const activeWidgetIds = new Set(
      Array.from(nextPageElements.getElements())
        .map(element => getElementId(element))
        .filter(notUndefined)
    )

    this.sendRerunBackMsg(
      this.widgetMgr.getActiveWidgetStates(activeWidgetIds),
      undefined,
      pageScriptHash,
      undefined,
      queryString,
      preserveQueryParams,
      isHistoryNavigation
    )

    // Update the UI optimistically instead of waiting for NewSession:
    // - Keep state.elements intact so late deltas from the old page apply safely.
    // - Keep state.currentPageScriptHash on the confirmed page so overlapping
    //   clicks still apply page-change query-param filtering.
    // Skip clicks on the confirmed page unless they cancel a pending switch.
    if (
      this.isServerConnected() &&
      this.getBaseUriParts() &&
      pageScriptHash &&
      (pageScriptHash !== currentPageScriptHash ||
        pendingPageScriptHash !== null)
    ) {
      if (pageScriptHash !== currentPageScriptHash) {
        // Seed the cache with nextPageElements (already filtered for
        // activeWidgetIds) so the first optimistic render avoids filtering twice.
        this.pendingPageElementsCache = {
          elements,
          mainScriptHash,
          result: nextPageElements,
        }
      }
      this.setState(prevState => ({
        pendingPageScriptHash:
          pageScriptHash === prevState.currentPageScriptHash
            ? null
            : pageScriptHash,
        // Only move scriptRunState from NOT_RUNNING. With runner.fastReruns
        // (default), the server replaces a running script without emitting
        // scriptIsRunning updates, so RERUN_REQUESTED would stay set after the
        // new run finishes.
        scriptRunState:
          prevState.scriptRunState === ScriptRunState.NOT_RUNNING
            ? ScriptRunState.RERUN_REQUESTED
            : prevState.scriptRunState,
      }))
    }
  }

  isAppInReadyState = (prevState: Readonly<State>): boolean => {
    return (
      this.state.connectionState === ConnectionState.CONNECTED &&
      this.state.scriptRunState === ScriptRunState.NOT_RUNNING &&
      prevState.scriptRunState === ScriptRunState.RUNNING &&
      prevState.connectionState === ConnectionState.CONNECTED
    )
  }

  sendRerunBackMsg = (
    widgetStates?: WidgetStates,
    fragmentId?: string,
    pageScriptHash?: string,
    isAutoRerun?: boolean,
    queryStringOverride?: string,
    preserveQueryParams?: boolean,
    isHistoryNavigation?: boolean
  ): void => {
    const baseUriParts = this.getBaseUriParts()
    if (!baseUriParts) {
      // If we don't have a connectionManager or if it doesn't have an active
      // websocket connection to the server (in which case
      // connectionManager.getBaseUriParts() returns undefined), we can't send a
      // rerun backMessage so just return early.
      LOG.error("Cannot send rerun backMessage when disconnected from server.")
      return
    }

    const { currentPageScriptHash, pendingPageScriptHash } = this.state
    let queryString = queryStringOverride ?? this.getQueryString()
    let pageName = ""

    const implicitPageScriptHash =
      pendingPageScriptHash ?? currentPageScriptHash

    if (pageScriptHash) {
      // The user specified exactly which page to run. We can simply use this
      // value in the BackMsg we send to the server.
      const isPageChange = pageScriptHash !== currentPageScriptHash
      // `st.page_link` always passes a query string ("" when `query_params` is
      // omitted), so a link to the current page replaces params not bound to a
      // widget, like a page change does. Back/Forward also passes one, but with
      // preserveQueryParams, so the URL it restored is left alone. The sidebar,
      // top nav, and logo omit the query string and keep the current params.
      const isSamePageLinkNavigation =
        !isPageChange && queryStringOverride !== undefined
      if (
        (isPageChange || isSamePageLinkNavigation) &&
        preserveQueryParams !== true
      ) {
        // Keep embed and widget-bound params, drop the rest, then append the
        // caller's query string (if any).
        const filteredParams = this.widgetMgr.filterParamsForPageChange(
          preserveEmbedQueryParams()
        )
        queryString = getQueryString(queryStringOverride, filteredParams)
        if (isPageChange) {
          // maybeUpdatePageUrl pushes the URL once the new page's name arrives.
          this.syncQueryParams(queryString)
        } else {
          // maybeUpdatePageUrl skips same-page runs, so update the URL here.
          this.applyQueryStringToUrl(queryString)
        }
      }
    } else if (implicitPageScriptHash) {
      // When the caller omits pageScriptHash (e.g. a widget interaction or the
      // main menu's "Rerun" action), target the pending page so the rerun does
      // not cancel an in-flight switch.
      pageScriptHash = implicitPageScriptHash
      // getQueryString() treats "" as unset and falls back to the URL, which
      // still holds the outgoing page's params until PageInfo arrives. Send the
      // destination's filtered params as-is instead.
      if (
        pendingPageScriptHash !== null &&
        queryStringOverride === undefined
      ) {
        queryString = normalizeQueryString(this.latestQueryParams)
      }
    } else {
      let pathname
      if (StreamlitConfig.MAIN_PAGE_BASE_URL) {
        pathname = parseUriIntoBaseParts(
          StreamlitConfig.MAIN_PAGE_BASE_URL
        ).pathname
      } else {
        pathname = baseUriParts.pathname
      }

      // We must be in the case where the user is navigating directly to a
      // non-main page of this app. Since we haven't received the list of the
      // app's pages from the server at this point, we fall back to requesting
      // the page to run via pageName, which we extract from
      // document.location.pathname.
      pageName = extractPageNameFromPathName(
        document.location.pathname,
        pathname
      )
      pageScriptHash = ""
    }

    // Built after the page-hash branch so same-page `st.page_link` clicks
    // report the updated URL in `st.context.url` on this rerun.
    const contextInfo = {
      timezone: getTimezone(),
      timezoneOffset: getTimezoneOffset(),
      locale: getLocaleLanguage(),
      url: getUrl(),
      isEmbedded: isEmbed(),
      colorScheme: this.getThemeColorScheme(),
    }

    this.rerunEpoch += 1
    const cachedMessageHashes =
      this.connectionManager?.advertiseMessageHashes(this.rerunEpoch) ?? []

    if (isHistoryNavigation === true) {
      this.historyNavigationEpoch = this.rerunEpoch
    } else if (
      isAutoRerun === true &&
      // Only re-stick while a history BackMsg is still awaiting NewSession
      // (backend pending coalesce). Do not re-stick after the history run's
      // NewSession (a later auto-rerun is a separate interrupt) or after a
      // superseding widget BackMsg (epoch gap — last-wins already dropped the
      // history bit on the backend).
      !this.hasReceivedNewSession &&
      this.historyNavigationEpoch === this.rerunEpoch - 1
    ) {
      this.historyNavigationEpoch = this.rerunEpoch
    }

    this.sendBackMsg(
      new BackMsg({
        rerunScript: {
          queryString,
          widgetStates,
          pageScriptHash,
          pageName,
          fragmentId,
          isAutoRerun,
          isHistoryNavigation,
          cachedMessageHashes,
          contextInfo,
          rerunRequestId: this.rerunEpoch,
        },
      })
    )
    if (!fragmentId) {
      // Reset page auto-rerun state while a full rerun is in flight:
      // - Suspend the timer so a tick cannot fire before NewSession and preempt
      //   a user trigger (e.g. button click or form submit).
      // - Detach from the prior run so stale finishes cannot re-arm it.
      // - Remember the suspended interval so reconnect recovery can re-trigger
      //   the run on reconnect, and keyed-fragment callback redirects can
      //   restore the timer.
      const suspendedInterval =
        this.pageAutoRerun?.interval ?? this.suspendedPageAutoRerunSeconds
      this.resetPageAutoRerunState()
      this.suspendedPageAutoRerunSeconds = suspendedInterval
    } else if (
      isAutoRerun !== true &&
      (this.pageAutoRerun !== null ||
        this.suspendedPageAutoRerunSeconds !== null ||
        (this.pendingPageAutoRerunSeconds ?? 0) > 0)
    ) {
      // Defer page auto-rerun ticks while a user-triggered fragment rerun is
      // pending or running so a page tick cannot preempt the fragment runner
      // and drop one-shot triggers (e.g. button clicks or form submits).
      this.pendingUserFragmentIds.add(fragmentId)
    }
    this.hasReceivedNewSession = false
  }

  /** Requests that the server stop running the script */
  stopScript = (): void => {
    if (!this.isServerConnected()) {
      LOG.error("Cannot stop app when disconnected from server.")
      return
    }

    if (
      this.state.scriptRunState === ScriptRunState.NOT_RUNNING ||
      this.state.scriptRunState === ScriptRunState.STOP_REQUESTED
    ) {
      // Don't queue up multiple stopScript requests
      return
    }

    const backMsg = new BackMsg({ stopScript: true })
    backMsg.type = "stopScript"
    this.sendBackMsg(backMsg)
    this.resetPageAutoRerunState()
    this.setState({ scriptRunState: ScriptRunState.STOP_REQUESTED })
  }

  /**
   * Shows a dialog asking the user to confirm they want to clear the cache
   */
  openClearCacheDialog = (): void => {
    if (this.isServerConnected()) {
      const newDialog: DialogProps = {
        type: DialogType.CLEAR_CACHE,
        confirmCallback: this.clearCache,
        onClose: () => {},
      }
      this.openDialog(newDialog)
    } else {
      LOG.error("Cannot clear cache: disconnected from server")
    }
  }

  /**
   * Shows a dialog with Deployment instructions
   */
  openDeployDialog = (): void => {
    const deployDialogProps: DialogProps = {
      type: DialogType.DEPLOY_DIALOG,
      onClose: this.closeDialog,
      showDeployError: this.showDeployError,
      isDeployErrorModalOpen:
        this.state.dialog?.type === DialogType.DEPLOY_ERROR,
      metricsMgr: this.metricsMgr,
      gitInfo: this.state.gitInfo,
    }
    this.openDialog(deployDialogProps)
  }

  /**
   * Asks the server to clear st.cache_data and st.cache_resource caches.
   */
  clearCache = (): void => {
    this.closeDialog()
    if (this.isServerConnected()) {
      const backMsg = new BackMsg({ clearCache: true })
      backMsg.type = "clearCache"
      this.sendBackMsg(backMsg)
    } else {
      LOG.error("Cannot clear cache: disconnected from server")
    }
  }

  /**
   * Sends an app heartbeat message through the websocket.
   * @param ackTimeoutMilliseconds - If non-zero, starts a timeout expecting a
   *   heartbeat_ack from the server within the specified milliseconds. If the
   *   ack is not received in time, the frontend will attempt to reconnect.
   *   This allows hosts to opt-in to connection health monitoring and configure
   *   the timeout.
   */
  sendAppHeartbeat = (ackTimeoutMilliseconds: number): void => {
    if (this.isServerConnected()) {
      const backMsg = new BackMsg({ appHeartbeat: true })
      backMsg.type = "appHeartbeat"
      this.sendBackMsg(backMsg)
      this.connectionManager?.onHeartbeatSent(ackTimeoutMilliseconds)
    } else {
      LOG.error("Cannot send app heartbeat: disconnected from server")
    }
  }

  /**
   * Handles heartbeat acknowledgment from the server.
   * This confirms the connection is healthy.
   */
  handleHeartbeatAck = (): void => {
    this.connectionManager?.onHeartbeatAckReceived()
  }

  /**
   * Sends a message back to the server.
   */
  private readonly sendBackMsg = (msg: BackMsg): void => {
    if (this.connectionManager) {
      LOG.info(msg)
      this.connectionManager.sendMessage(msg)
    } else {
      LOG.error(
        `Not connected. Cannot send back message: ${msg.type ?? "unknown"}`
      )
    }
  }

  /**
   * Updates the app body when there's a connection error.
   */
  handleConnectionError = (errDetails: ErrorDetails): void => {
    // Don't show the error dialog if it has been dismissed for this session
    if (this.state.connectionErrorDismissed) {
      return
    }

    // This is just a regular error dialog, but with type CONNECTION_ERROR
    // instead of WARNING, so we can rescind the dialog later when reconnected.
    this.showError("Connection error", errDetails, DialogType.CONNECTION_ERROR)
  }

  /**
   * Indicates whether we're connected to the server.
   */
  isServerConnected = (): boolean => {
    return this.connectionManager
      ? this.connectionManager.isConnected()
      : false
  }

  aboutCallback = (): void => {
    const { menuItems } = this.state
    const newDialog: DialogProps = {
      type: DialogType.ABOUT,
      onClose: this.closeDialog,
      aboutSectionMd: menuItems?.aboutSectionMd,
    }
    this.openDialog(newDialog)
  }

  /**
   * Prints the app, if the app is in IFrame
   * it prints the content of the IFrame.
   * Before printing this function ensures the app has fully loaded,
   * by checking if we're in ScriptRunState.NOT_RUNNING state.
   */
  printCallback = (): void => {
    const { scriptRunState } = this.state
    if (scriptRunState !== ScriptRunState.NOT_RUNNING) {
      // eslint-disable-next-line eslint-core/no-restricted-globals -- Class component callback polling cannot use React hooks.
      setTimeout(this.printCallback, 500)
      return
    }
    let windowToPrint
    try {
      const htmlIFrameElement = getIFrameEnclosingApp(this.embeddingId)
      if (htmlIFrameElement?.contentWindow) {
        windowToPrint = htmlIFrameElement.contentWindow.window
      } else {
        windowToPrint = window
      }
    } catch {
      windowToPrint = window
    } finally {
      windowToPrint ??= window
      windowToPrint.print()
    }
  }

  screencastCallback = (): void => {
    const { scriptName } = this.state
    const { startRecording } = this.props.screenCast
    const date = getScreencastTimestamp()

    startRecording(`streamlit-${scriptName}-${date}`)
  }

  handleFullScreen = (isFullScreen: boolean): void => {
    this.setState({ isFullScreen })
  }

  /**
   * Set streamlit-lib specific configurations.
   */
  setLibConfig = (libConfig: LibConfig): void => {
    this.setState({ libConfig })
  }

  /**
   * Set streamlit-app specific configurations.
   */
  setAppConfig = (appConfig: AppConfig): void => {
    this.setState({ appConfig })
  }

  addScriptFinishedHandler = (func: () => void): void => {
    this.setState((prevState, _) => {
      return {
        scriptFinishedHandlers: prevState.scriptFinishedHandlers.concat(func),
      }
    })
  }

  removeScriptFinishedHandler = (func: () => void): void => {
    this.setState((prevState, _) => {
      return {
        scriptFinishedHandlers: prevState.scriptFinishedHandlers.filter(
          h => h !== func
        ),
      }
    })
  }

  getBaseUriParts = (): URL | undefined =>
    this.connectionManager
      ? this.connectionManager.getBaseUriParts()
      : undefined

  getQueryString = (): string => {
    const queryParams = this.latestQueryParams

    const queryString =
      queryParams && queryParams.length > 0
        ? queryParams
        : document.location.search

    return normalizeQueryString(queryString)
  }

  getThemeColorScheme = (): string => {
    const { activeTheme } = this.props.theme

    if (hasLightBackgroundColor(activeTheme.emotion)) {
      return "light"
    }
    return "dark"
  }

  showDeployButton = (): boolean => {
    return (
      isLocalhost() &&
      showDevelopmentOptions(this.state.isOwner, this.state.toolbarMode) &&
      this.sessionInfo.isSet &&
      !this.sessionInfo.isHello
    )
  }

  deployButtonClicked = (): void => {
    this.metricsMgr.enqueue("menuClick", {
      label: "deployButtonInApp",
    })
    this.sendLoadGitInfoBackMsg()
    this.openDeployDialog()
  }

  requestFileURLs = (requestId: string, files: File[]): void => {
    const isConnected = this.isServerConnected()
    const isSessionInfoSet = this.sessionInfo.isSet
    if (isConnected && isSessionInfoSet) {
      const backMsg = new BackMsg({
        fileUrlsRequest: {
          requestId,
          fileNames: files.map(f => f.name),
          sessionId: this.sessionInfo.current.sessionId,
        },
      })
      backMsg.type = "fileUrlsRequest"
      this.sendBackMsg(backMsg)
    } else {
      // Reject the request immediately with an error. This can happen on mobile
      // browsers when the file picker is open for an extended period causing
      // the WebSocket connection to time out.
      //
      // We can't queue and retry because reconnection triggers a script rerun,
      // which remounts the FileUploader component and invalidates the promise
      // callback. The user needs to re-select the file after reconnection.
      LOG.warn(
        `Cannot request file URLs (isServerConnected: ${isConnected}, isSessionInfoSet: ${isSessionInfoSet})`
      )
      this.uploadClient.onFileURLsResponse({
        responseId: requestId,
        errorMsg:
          "Connection lost. Please wait for the app to reconnect, then try again.",
      })
    }
  }

  handleKeyDown = (keyName: string, keyboardEvent?: KeyboardEvent): void => {
    // See `isKeyboardEventFromEditableTarget` for editable/shadow DOM behavior.
    // We never fire global single-letter shortcuts while the user is typing.
    if (
      (keyName === "c" || keyName === "r") &&
      isKeyboardEventFromEditableTarget(keyboardEvent)
    ) {
      return
    }

    switch (keyName) {
      case "c":
        // CLEAR CACHE
        if (
          showDevelopmentOptions(this.state.isOwner, this.state.toolbarMode)
        ) {
          this.openClearCacheDialog()
        }
        break
      case "r":
        // RERUN
        this.rerunScript()
        break
    }
  }

  handleKeyUp = (keyName: string): void => {
    if (keyName === "esc") {
      this.props.screenCast.stopRecording()
    }
  }

  /**
   * Checks if there are any app-defined menu items configured via st.set_page_config
   */
  private readonly hasAppDefinedMenuItems = (): boolean => {
    const { menuItems } = this.state
    return Boolean(
      // eslint-disable-next-line @typescript-eslint/prefer-nullish-coalescing -- blank about text still lets other menu items count
      menuItems?.aboutSectionMd ||
      // eslint-disable-next-line @typescript-eslint/prefer-nullish-coalescing -- blank help url still lets the bug-report item count
      (menuItems?.getHelpUrl && menuItems.hideGetHelp !== true) ||
      (menuItems?.reportABugUrl && menuItems.hideReportABug !== true)
    )
  }

  /**
   * Determines whether the toolbar should be visible based on embed mode,
   * toolbar mode settings, and availability of host menu/toolbar items.
   */
  private readonly shouldShowToolbar = (
    hostMenuItems: IMenuItem[],
    hostToolbarItems: IToolbarItem[]
  ): boolean => {
    // Show toolbar if not embedded or if specifically configured to display in embed mode
    const isToolbarAllowedInEmbed = !isEmbed() || isToolbarDisplayed()

    // Determine if toolbar has content to show based on toolbar mode
    let hasContentToShow: boolean
    if (this.state.toolbarMode === Config.ToolbarMode.MINIMAL) {
      // In minimal mode, only show toolbar if there are menu items to display
      hasContentToShow =
        hostMenuItems.length > 0 ||
        hostToolbarItems.length > 0 ||
        this.hasAppDefinedMenuItems()
    } else {
      // In non-minimal modes, always show the toolbar
      hasContentToShow = true
    }

    return isToolbarAllowedInEmbed && hasContentToShow
  }

  /**
   * Returns the main-script-only view of `elements` shown while a page switch
   * is pending, memoized so unrelated re-renders keep a stable `AppRoot`.
   */
  private getMainScriptOnlyElements(
    elements: AppRoot,
    mainScriptHash: string
  ): AppRoot {
    if (
      this.pendingPageElementsCache?.elements === elements &&
      this.pendingPageElementsCache.mainScriptHash === mainScriptHash
    ) {
      return this.pendingPageElementsCache.result
    }
    const result = this.appNavigation.clearPageElements(
      elements,
      mainScriptHash
    )
    this.pendingPageElementsCache = { elements, mainScriptHash, result }
    return result
  }

  override render(): JSX.Element {
    const {
      allowRunOnSave,
      connectionState,
      dialog,
      elements,
      initialSidebarState,
      menuItems,
      isFullScreen,
      scriptRunId,
      scriptRunState,
      userSettings,
      hideTopBar,
      hideSidebarNav,
      expandSidebarNav,
      sidebarNavVisibleItems,
      currentPageScriptHash,
      pendingPageScriptHash,
      mainScriptHash,
      hostHideSidebarNav,
      pageLinkBaseUrl,
      sidebarChevronDownshift,
      hostMenuItems,
      hostToolbarItems,
      libConfig,
      inputsDisabled,
      appPages,
      navSections,
      navigationPosition,
      scriptChangedOnDisk,
    } = this.state

    const displayedPageScriptHash =
      pendingPageScriptHash ?? currentPageScriptHash
    const displayedElements =
      pendingPageScriptHash !== null
        ? this.getMainScriptOnlyElements(elements, mainScriptHash)
        : elements

    // Always use sidebar navigation on mobile, regardless of the server setting
    const effectiveNavigationPosition = this.props.isMobileViewport
      ? Navigation.Position.SIDEBAR
      : navigationPosition

    const developmentMode = showDevelopmentOptions(
      this.state.isOwner,
      this.state.toolbarMode
    )

    const outerDivClass = [
      "stApp",
      getEmbeddingIdClassName(this.embeddingId),
      isEmbed() && "streamlit-embedded",
      userSettings.wideMode && "streamlit-wide",
    ]
      .filter(Boolean)
      .join(" ")

    const renderedDialog: React.ReactNode = dialog
      ? StreamlitDialog({
          ...dialog,
          onClose: this.closeDialog,
        })
      : null

    // Determine toolbar visibility using helper method
    const showToolbar = this.shouldShowToolbar(hostMenuItems, hostToolbarItems)
    const showPadding = !isEmbed() || isPaddingDisplayed()
    const disableScrolling = isScrollingHidden()

    return (
      <StreamlitContextProvider
        initialSidebarState={initialSidebarState}
        initialSidebarWidth={this.state.initialSidebarWidth}
        appRootRef={this.appRootRef}
        pageLinkBaseUrl={pageLinkBaseUrl}
        currentPageScriptHash={displayedPageScriptHash}
        onPageChange={this.onPageChange}
        navSections={navSections}
        appPages={appPages}
        appLogo={displayedElements.logo}
        sidebarChevronDownshift={sidebarChevronDownshift}
        expandSidebarNav={expandSidebarNav}
        sidebarNavVisibleItems={sidebarNavVisibleItems}
        hideSidebarNav={
          hideSidebarNav ||
          hostHideSidebarNav ||
          effectiveNavigationPosition === Navigation.Position.TOP
        }
        isFullScreen={isFullScreen}
        setFullScreen={this.handleFullScreen}
        activeTheme={this.props.theme.activeTheme}
        setTheme={this.setAndSendTheme}
        availableThemes={this.props.theme.availableThemes}
        fragmentIdsThisRun={this.state.fragmentIdsThisRun}
        scriptRunFinishedSequence={this.state.scriptRunFinishedSequence}
        scriptRunFinishedFragmentIds={this.state.scriptRunFinishedFragmentIds}
        locale={window.navigator.language}
        formsData={this.state.formsData}
        scriptRunState={scriptRunState}
        scriptRunId={scriptRunId}
        stopScript={this.stopScript}
        // LibConfig properties
        mapboxToken={libConfig.mapboxToken}
        enforceDownloadInNewTab={libConfig.enforceDownloadInNewTab}
        resourceCrossOriginMode={libConfig.resourceCrossOriginMode}
        showErrorLinks={this.state.showErrorLinks}
        disableDataExport={this.state.disableDataExport}
        backendOperationClient={this.backendOperationClient}
        // In-error "install skills" callout. Gated on the server's
        // recommendation plus localhost/embed (consistent with the exception
        // box's own AI-links gate), not-yet-installed-this-session, and not
        // permanently dismissed. `localStorageAvailable()` matches the toast's
        // fail-closed behavior: without storage we can't remember a dismissal,
        // so don't offer something the user can't make stick.
        //
        // Mutually exclusive with the proactive nudge toast (`!showSkillsNudge`):
        // the two never show at once. The 24h snooze is intentionally NOT checked
        // here — once the toast is snoozed/closed (`showSkillsNudge` flips false),
        // an error is a higher-intent moment than a snoozed proactive nudge, so
        // the callout may then appear. A permanent "don't show again" (or an
        // install) from either surface suppresses both.
        skillsInstallEnabled={
          this.state.recommendSkillsInstall &&
          this.skillsCalloutEnvEligible &&
          !this.state.skillsInstalledThisSession &&
          !this.state.skillsInstallFailedThisSession &&
          !isSkillsNudgeDismissed() &&
          !this.state.showSkillsNudge
        }
        onInstallSkills={this.handleErrorCalloutInstall}
        onSkillsCalloutShown={this.handleErrorCalloutShown}
      >
        <GlobalHotkeys
          keyName="r,c,esc"
          onKeyDown={this.handleKeyDown}
          onKeyUp={this.handleKeyUp}
        >
          <StyledApp
            ref={this.appRootRef}
            className={outerDivClass}
            data-testid="stApp"
            data-test-script-state={
              scriptRunId === INITIAL_SCRIPT_RUN_ID
                ? "initial"
                : scriptRunState
            }
            data-test-connection-state={connectionState}
          >
            <AppView
              endpoints={this.endpoints}
              sendMessageToHost={this.hostCommunicationMgr.sendMessageToHost}
              elements={displayedElements}
              widgetMgr={this.widgetMgr}
              uploadClient={this.uploadClient}
              navigationPosition={effectiveNavigationPosition}
              wideMode={userSettings.wideMode}
              embedded={isEmbed()}
              showPadding={showPadding}
              disableScrolling={disableScrolling}
              addScriptFinishedHandler={this.addScriptFinishedHandler}
              removeScriptFinishedHandler={this.removeScriptFinishedHandler}
              widgetsDisabled={
                inputsDisabled || connectionState !== ConnectionState.CONNECTED
              }
              showToolbar={showToolbar}
              disableFullscreenMode={libConfig.disableFullscreenMode}
              componentRegistry={this.componentRegistry}
              skillsNudge={
                this.state.showSkillsNudge ? (
                  <SkillsNudgeToast
                    onInstall={this.handleToastInstall}
                    onSnooze={this.handleSkillsNudgeSnooze}
                    onDontShowAgain={this.handleSkillsNudgeDontShowAgain}
                    onClose={this.handleSkillsNudgeClose}
                  />
                ) : undefined
              }
              topRightContent={
                <>
                  {!hideTopBar && (
                    <StatusWidget
                      connectionState={connectionState}
                      scriptRunState={scriptRunState}
                      rerunScript={this.rerunScript}
                      stopScript={this.stopScript}
                      allowRunOnSave={allowRunOnSave}
                      showScriptChangedActions={scriptChangedOnDisk}
                    />
                  )}
                  {!hideTopBar && (
                    <ToolbarActions
                      hostToolbarItems={hostToolbarItems}
                      sendMessageToHost={
                        this.hostCommunicationMgr.sendMessageToHost
                      }
                      metricsMgr={this.metricsMgr}
                    />
                  )}
                  {this.showDeployButton() && !scriptChangedOnDisk && (
                    <DeployButton onClick={this.deployButtonClicked} />
                  )}
                  {!hideTopBar && (
                    <MainMenu
                      isServerConnected={this.isServerConnected()}
                      quickRerunCallback={this.rerunScript}
                      clearCacheCallback={this.openClearCacheDialog}
                      aboutCallback={this.aboutCallback}
                      printCallback={this.printCallback}
                      screencastCallback={this.screencastCallback}
                      screenCastState={this.props.screenCast.currentState}
                      hostMenuItems={hostMenuItems}
                      developmentMode={developmentMode}
                      sendMessageToHost={
                        this.hostCommunicationMgr.sendMessageToHost
                      }
                      menuItems={menuItems}
                      metricsMgr={this.metricsMgr}
                      toolbarMode={this.state.toolbarMode}
                      runOnSave={this.state.userSettings.runOnSave}
                      onRunOnSaveChange={this.handleRunOnSaveChange}
                      allowRunOnSave={allowRunOnSave && developmentMode}
                      streamlitVersion={
                        this.sessionInfo.isSet
                          ? this.sessionInfo.current.streamlitVersion
                          : undefined
                      }
                    />
                  )}
                </>
              }
            />
            {renderedDialog}
          </StyledApp>
        </GlobalHotkeys>
      </StreamlitContextProvider>
    )
  }
}

const AppWithScreenCast = withScreencast(App)

// Wrapper component to handle viewport size
const AppWrapper: React.FC<
  Omit<Props, "isMobileViewport" | "screenCast">
> = props => {
  const { isMobile } = useViewportSize()
  return <AppWithScreenCast {...props} isMobileViewport={isMobile} />
}

export default AppWrapper
