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
  type FC,
  type PropsWithChildren,
  type ReactElement,
  useRef,
} from "react"

import {
  fireEvent,
  render as reactTestingLibraryRender,
  type RenderOptions,
  type RenderResult,
} from "@testing-library/react"

import { Config, PageConfig } from "@streamlit/protobuf"

import {
  BackendOperationContext,
  type BackendOperationContextProps,
} from "./components/core/BackendOperationContext"
import {
  FormsContext,
  type FormsContextProps,
} from "./components/core/FormsContext"
import { FlexContext } from "./components/core/Layout/FlexContext"
import { Direction } from "./components/core/Layout/utils"
import {
  LibConfigContext,
  type LibConfigContextProps,
} from "./components/core/LibConfigContext"
import {
  NavigationContext,
  type NavigationContextProps,
} from "./components/core/NavigationContext"
import {
  ScriptRunContext,
  type ScriptRunContextProps,
} from "./components/core/ScriptRunContext"
import {
  SidebarConfigContext,
  type SidebarConfigContextProps,
} from "./components/core/SidebarConfigContext"
import {
  SkillsInstallContext,
  type SkillsInstallContextProps,
} from "./components/core/SkillsInstallContext"
import {
  ThemeContext,
  type ThemeContextProps,
} from "./components/core/ThemeContext"
import ThemeProvider from "./components/core/ThemeProvider"
import {
  ViewStateContext,
  type ViewStateContextProps,
} from "./components/core/ViewStateContext"
import { WindowDimensionsProvider } from "./components/shared/WindowDimensions/Provider"
import { mockTheme } from "./mocks/mockTheme"
import { ScriptRunState } from "./ScriptRunState"
import { createFormsData } from "./WidgetStateManager"

const flexContextValue = {
  direction: Direction.VERTICAL,
  isInHorizontalLayout: false,
  isDirectlyInColumn: false,
  isInRoot: false,
  isInContentWidthContainer: false,
}

const defaultLibConfigContextValue = {
  locale: "en-US",
  mapboxToken: undefined,
  enforceDownloadInNewTab: undefined,
  resourceCrossOriginMode: undefined,
  showErrorLinks: Config.ShowErrorLinks.SHOW_ERROR_LINKS_AUTO,
  disableDataExport: false,
}

const defaultSidebarConfigContextValue = {
  initialSidebarState: PageConfig.SidebarState.AUTO,
  appLogo: null,
  sidebarChevronDownshift: 0,
  expandSidebarNav: false,
  hideSidebarNav: false,
  isSidebarLocked: false,
}

const defaultThemeContextValue = {
  activeTheme: mockTheme,
  setTheme: () => {},
  availableThemes: [],
}

const defaultNavigationContextValue = {
  pageLinkBaseUrl: "",
  currentPageScriptHash: "",
  onPageChange: () => {},
  navSections: [],
  appPages: [],
}

const defaultViewStateContextValue = {
  isFullScreen: false,
  setFullScreen: () => {},
}

const defaultScriptRunContextValue = {
  stopScript: () => {},
  scriptRunState: ScriptRunState.NOT_RUNNING,
  scriptRunId: "script run 123",
  fragmentIdsThisRun: [],
  scriptRunFinishedSequence: 0,
  scriptRunFinishedFragmentIds: [],
}

const defaultBackendOperationContextValue = {
  backendOperationClient: undefined,
}

export const TestAppWrapper: FC<PropsWithChildren> = ({ children }) => {
  return (
    <ThemeProvider theme={mockTheme.emotion}>
      <WindowDimensionsProvider>
        <FlexContext.Provider value={flexContextValue}>
          <LibConfigContext.Provider value={defaultLibConfigContextValue}>
            <SidebarConfigContext.Provider
              value={defaultSidebarConfigContextValue}
            >
              <ThemeContext.Provider value={defaultThemeContextValue}>
                <ViewStateContext.Provider
                  value={defaultViewStateContextValue}
                >
                  <NavigationContext.Provider
                    value={defaultNavigationContextValue}
                  >
                    <ScriptRunContext.Provider
                      value={defaultScriptRunContextValue}
                    >
                      <BackendOperationContext.Provider
                        value={defaultBackendOperationContextValue}
                      >
                        {children}
                      </BackendOperationContext.Provider>
                    </ScriptRunContext.Provider>
                  </NavigationContext.Provider>
                </ViewStateContext.Provider>
              </ThemeContext.Provider>
            </SidebarConfigContext.Provider>
          </LibConfigContext.Provider>
        </FlexContext.Provider>
      </WindowDimensionsProvider>
    </ThemeProvider>
  )
}

/**
 * Use react-testing-library to render a ReactElement. The element will be
 * wrapped in our ThemeProvider.
 */
export function render(
  ui: ReactElement,
  options?: Omit<RenderOptions, "queries">
): RenderResult {
  return reactTestingLibraryRender(ui, {
    wrapper: ({ children }) => <TestAppWrapper>{children}</TestAppWrapper>,
    ...options,
  })
}

/**
 * Fires a copy event on `target` and reports what the component did: the
 * `text/plain` it put on the clipboard (null if none) and whether it
 * prevented the default copy.
 */
export function fireCopyEvent(target: HTMLElement): {
  text: string | null
  defaultPrevented: boolean
} {
  const setData = vi.fn()
  const eventWasNotPrevented = fireEvent.copy(target, {
    clipboardData: { setData },
  })
  const text: unknown = setData.mock.calls[0]?.[1]
  return {
    text: typeof text === "string" ? text : null,
    defaultPrevented: !eventWasNotPrevented,
  }
}

export function mockWindowLocation(hostname: string): void {
  // Mock window.location by creating a new object
  // Source: https://www.benmvp.com/blog/mocking-window-location-methods-jest-jsdom/
  // @ts-expect-error - location is required, so delete is a type error
  delete window.location

  const hasScheme = /^https?:\/\//.test(hostname)
  const origin = hasScheme ? new URL(hostname).origin : `https://${hostname}`

  const mockLocation: Partial<Location> = {
    assign: vi.fn(),
    hostname: hasScheme ? new URL(hostname).hostname : hostname,
    origin,
    // App reads location.search while building its initial query params.
    search: "",
  }
  // @ts-expect-error - partial Location is not assignable to string & Location
  window.location = mockLocation
}

/**
 * Options for overriding context values in renderWithContexts.
 * All properties are optional - only provide the contexts you need to override.
 */
export interface RenderWithContextsOptions {
  viewStateContext?: Partial<ViewStateContextProps>
  libConfigContext?: Partial<LibConfigContextProps>
  /**
   * Sidebar config context overrides. Note: `appRootRef` accepts a boolean here -
   * when true, the helper creates a wrapper div with data-testid="stApp" and
   * provides the ref through context (mirroring App.tsx behavior).
   */
  sidebarConfigContext?: Partial<
    Omit<SidebarConfigContextProps, "appRootRef" | "isSidebarLocked">
  > & {
    appRootRef?: boolean
  }
  themeContext?: Partial<ThemeContextProps>
  navigationContext?: Partial<NavigationContextProps>
  formsContext?: Partial<FormsContextProps>
  scriptRunContext?: Partial<ScriptRunContextProps>
  backendOperationContext?: Partial<BackendOperationContextProps>
  skillsInstallContext?: Partial<SkillsInstallContextProps>
}

/**
 * Extended RenderResult that includes a rerender function supporting context updates
 */
export interface RenderWithContextsResult extends RenderResult {
  /**
   * Re-render the component with updated context values.
   * Merges new context props with existing ones (shallow merge).
   *
   * @param component The component to render (usually the same component with updated props)
   * @param options Context overrides to merge with existing values
   */
  rerenderWithContexts: (
    component: ReactElement,
    options?: RenderWithContextsOptions
  ) => void
}

/**
 * Use react-testing-library to render a ReactElement. The element will be
 * wrapped in Providers for ViewStateContext, LibConfigContext, SidebarConfigContext,
 * ThemeContext, NavigationContext, FormsContext, and ScriptRunContext.
 *
 * Returns an extended RenderResult with a `rerenderWithContexts` method that
 * allows updating context values during re-renders.
 *
 * @param component The React component to render
 * @param options Context overrides (all optional)
 * @returns Extended render result with rerenderWithContexts method
 *
 * @example
 * renderWithContexts(<MyComponent />, {
 *   navigationContext: { appPages: [...] },
 *   themeContext: { activeTheme: customTheme },
 *   viewStateContext: { isFullScreen: true }
 * })
 */
export const renderWithContexts = (
  component: ReactElement,
  options: RenderWithContextsOptions = {}
): RenderWithContextsResult => {
  // Track current context values across rerenders.
  // The Wrapper component below reads these on each render,
  // so updating them in rerenderWithContexts will affect subsequent renders.

  // Use let to allow reassignment in rerenderWithContexts
  let currentLibConfigContextProps: LibConfigContextProps = {
    locale: "en-US",
    // Flattened libConfig properties:
    mapboxToken: undefined,
    enforceDownloadInNewTab: undefined,
    resourceCrossOriginMode: undefined,
    showErrorLinks: Config.ShowErrorLinks.SHOW_ERROR_LINKS_AUTO,
    disableDataExport: false,
    ...options.libConfigContext,
  }

  let currentSidebarConfigContextProps: SidebarConfigContextProps = {
    initialSidebarState: PageConfig.SidebarState.AUTO,
    appLogo: null,
    sidebarChevronDownshift: 0,
    expandSidebarNav: false,
    hideSidebarNav: false,
    // Note: appRootRef is handled separately in the Wrapper component
    ...(options.sidebarConfigContext
      ? Object.fromEntries(
          Object.entries(options.sidebarConfigContext).filter(
            ([key]) => key !== "appRootRef"
          )
        )
      : {}),
    // Derive isSidebarLocked from initialSidebarState so tests can't provide
    // an inconsistent context value.
    isSidebarLocked:
      (options.sidebarConfigContext?.initialSidebarState ??
        PageConfig.SidebarState.AUTO) === PageConfig.SidebarState.LOCKED,
  }

  // Track whether we should create an app root wrapper
  const shouldCreateAppRoot = options.sidebarConfigContext?.appRootRef === true

  let currentThemeContextProps: ThemeContextProps = {
    activeTheme: mockTheme,
    setTheme: vi.fn(),
    availableThemes: [],
    ...options.themeContext,
  }

  let currentNavigationContextProps: NavigationContextProps = {
    pageLinkBaseUrl: "",
    currentPageScriptHash: "",
    onPageChange: vi.fn(),
    navSections: [],
    appPages: [],
    ...options.navigationContext,
  }

  let currentViewStateContextProps: ViewStateContextProps = {
    isFullScreen: false,
    setFullScreen: vi.fn(),
    ...options.viewStateContext,
  }

  let currentScriptRunContextProps: ScriptRunContextProps = {
    scriptRunState: ScriptRunState.NOT_RUNNING,
    scriptRunId: "script run 123",
    fragmentIdsThisRun: [],
    scriptRunFinishedSequence: 0,
    scriptRunFinishedFragmentIds: [],
    stopScript: vi.fn(),
    ...options.scriptRunContext,
  }

  let currentFormsContextProps: FormsContextProps = {
    formsData: createFormsData(),
    ...options.formsContext,
  }

  let currentBackendOperationContextProps: BackendOperationContextProps = {
    backendOperationClient: undefined,
    ...options.backendOperationContext,
  }

  // Shared single callout slot so the dedup behavior (first eligible
  // ExceptionElement wins) matches production when several are rendered.
  let skillsCalloutOwner: symbol | null = null
  let currentSkillsInstallContextProps: SkillsInstallContextProps = {
    enabled: false,
    onInstall: () => Promise.resolve(undefined),
    onShown: vi.fn(),
    claimCallout: (token: symbol): boolean => {
      if (skillsCalloutOwner === null || skillsCalloutOwner === token) {
        skillsCalloutOwner = token
        return true
      }
      return false
    },
    releaseCallout: (token: symbol): void => {
      if (skillsCalloutOwner === token) {
        skillsCalloutOwner = null
      }
    },
    ...options.skillsInstallContext,
  }

  const Wrapper: FC<PropsWithChildren> = ({ children }) => {
    // Create ref for app root if needed
    const appRootRef = useRef<HTMLDivElement>(null)

    // Build the actual sidebar config with the ref if needed
    // Note: We intentionally don't use useMemo here because rerenderWithContexts
    // needs to update the context value on each rerender when currentSidebarConfigContextProps changes.
    const sidebarConfigValue: SidebarConfigContextProps = {
      ...currentSidebarConfigContextProps,
      ...(shouldCreateAppRoot && { appRootRef }),
    }

    const content = shouldCreateAppRoot ? (
      <div data-testid="stApp" ref={appRootRef}>
        {children}
      </div>
    ) : (
      children
    )

    return (
      <ThemeProvider theme={mockTheme.emotion}>
        <WindowDimensionsProvider>
          <FlexContext.Provider value={flexContextValue}>
            <LibConfigContext.Provider value={currentLibConfigContextProps}>
              <SidebarConfigContext.Provider value={sidebarConfigValue}>
                <ThemeContext.Provider value={currentThemeContextProps}>
                  <NavigationContext.Provider
                    value={currentNavigationContextProps}
                  >
                    <ViewStateContext.Provider
                      value={currentViewStateContextProps}
                    >
                      <ScriptRunContext.Provider
                        value={currentScriptRunContextProps}
                      >
                        <BackendOperationContext.Provider
                          value={currentBackendOperationContextProps}
                        >
                          <FormsContext.Provider
                            value={currentFormsContextProps}
                          >
                            <SkillsInstallContext.Provider
                              value={currentSkillsInstallContextProps}
                            >
                              {content}
                            </SkillsInstallContext.Provider>
                          </FormsContext.Provider>
                        </BackendOperationContext.Provider>
                      </ScriptRunContext.Provider>
                    </ViewStateContext.Provider>
                  </NavigationContext.Provider>
                </ThemeContext.Provider>
              </SidebarConfigContext.Provider>
            </LibConfigContext.Provider>
          </FlexContext.Provider>
        </WindowDimensionsProvider>
      </ThemeProvider>
    )
  }

  const result = reactTestingLibraryRender(component, {
    wrapper: Wrapper,
  })

  return {
    ...result,
    rerenderWithContexts: (
      newComponent: ReactElement,
      newOptions?: RenderWithContextsOptions
    ): void => {
      // Update context values if provided
      if (newOptions?.viewStateContext) {
        currentViewStateContextProps = {
          ...currentViewStateContextProps,
          ...newOptions.viewStateContext,
        }
      }
      if (newOptions?.libConfigContext) {
        currentLibConfigContextProps = {
          ...currentLibConfigContextProps,
          ...newOptions.libConfigContext,
        }
      }
      if (newOptions?.sidebarConfigContext) {
        // Filter out appRootRef since it's handled separately (boolean in options vs RefObject in context)
        const filteredSidebarConfig = Object.fromEntries(
          Object.entries(newOptions.sidebarConfigContext).filter(
            ([key]) => key !== "appRootRef"
          )
        )
        const newInitialSidebarState =
          newOptions.sidebarConfigContext.initialSidebarState ??
          currentSidebarConfigContextProps.initialSidebarState
        currentSidebarConfigContextProps = {
          ...currentSidebarConfigContextProps,
          ...filteredSidebarConfig,
          // Re-derive so it stays consistent with initialSidebarState.
          isSidebarLocked:
            newInitialSidebarState === PageConfig.SidebarState.LOCKED,
        }
      }
      if (newOptions?.themeContext) {
        currentThemeContextProps = {
          ...currentThemeContextProps,
          ...newOptions.themeContext,
        }
      }
      if (newOptions?.navigationContext) {
        currentNavigationContextProps = {
          ...currentNavigationContextProps,
          ...newOptions.navigationContext,
        }
      }
      if (newOptions?.formsContext) {
        currentFormsContextProps = {
          ...currentFormsContextProps,
          ...newOptions.formsContext,
        }
      }
      if (newOptions?.backendOperationContext) {
        currentBackendOperationContextProps = {
          ...currentBackendOperationContextProps,
          ...newOptions.backendOperationContext,
        }
      }
      if (newOptions?.scriptRunContext) {
        currentScriptRunContextProps = {
          ...currentScriptRunContextProps,
          ...newOptions.scriptRunContext,
        }
      }
      if (newOptions?.skillsInstallContext) {
        currentSkillsInstallContextProps = {
          ...currentSkillsInstallContextProps,
          ...newOptions.skillsInstallContext,
        }
      }
      // Use the original rerender with the wrapper
      result.rerender(newComponent)
    },
  }
}

/**
 * Strings and their length in UTF-16 code units, which the browser counts as
 * `value.length` and the server as `browser_text.utf16_length`. The max_chars
 * tests of `useOnInputChange` and `ChatInput` use them. The same strings are in
 * `_MAX_CHARS_PARITY` in lib/tests/streamlit/elements/lib/browser_text_test.py,
 * which checks the server's count. Change both together.
 */
export const MAX_CHARS_PARITY: [name: string, text: string, units: number][] =
  [
    ["ascii", "abcde", 5],
    // 漢字のテスト, in the Basic Multilingual Plane.
    ["cjk", "\u6f22\u5b57\u306e\u30c6\u30b9\u30c8", 6],
    // Three grinning faces, each a surrogate pair.
    ["astral_emoji", "\u{1F600}\u{1F600}\u{1F600}", 6],
    // "e" and a combining acute accent, twice.
    ["combining_marks", "e\u0301e\u0301", 4],
    // A family: woman, zero-width joiner, woman, zero-width joiner, girl.
    ["zwj_sequence", "\u{1F469}\u200D\u{1F469}\u200D\u{1F467}", 8],
    // The German flag, two regional indicator symbols.
    ["flag", "\u{1F1E9}\u{1F1EA}", 4],
    ["line_breaks", "a\nb\nc", 5],
    ["mixed", "a\u{1F600}e\u0301\n\u6f22", 7],
  ]

/**
 * Helper function to create a simple test File object.
 */
export function createTestFile(
  fileName: string,
  content: string | ArrayBuffer = "content",
  mimeType?: string
): File {
  // Auto-detect mime type from extension if not provided
  if (!mimeType) {
    const ext = fileName.split(".").pop()?.toLowerCase()
    const mimeTypes: Record<string, string> = {
      txt: "text/plain",
      pdf: "application/pdf",
      exe: "application/exe",
      jpg: "image/jpeg",
      jpeg: "image/jpeg",
      png: "image/png",
      html: "text/html",
      js: "application/javascript",
      json: "application/json",
    }
    mimeType = mimeTypes[ext ?? ""] || "application/octet-stream"
  }

  return new File([content], fileName, { type: mimeType })
}

/**
 * Helper function to create a File object with webkitRelativePath for testing directory uploads.
 * This simulates how browsers provide files when a directory is selected.
 */
export function createFileWithPath(
  content: string | ArrayBuffer,
  fileName: string,
  relativePath: string,
  mimeType: string = "text/plain"
): File {
  const file = new File([content], fileName, { type: mimeType })
  Object.assign(file, { webkitRelativePath: relativePath })
  return file
}

/**
 * Helper function to create multiple files representing a directory structure.
 * Each file will have the appropriate webkitRelativePath set.
 */
export function createDirectoryFiles(
  files: Array<{
    content: string | ArrayBuffer
    path: string
    mimeType?: string
  }>
): File[] {
  return files.map(({ content, path, mimeType = "text/plain" }) => {
    // eslint-disable-next-line @typescript-eslint/prefer-nullish-coalescing -- blank file name uses file
    const fileName = path.split("/").pop() || "file"
    return createFileWithPath(content, fileName, path, mimeType)
  })
}

export interface EllipsizedLabelMock {
  /** Replace the mocked content and viewport widths. Call before render. */
  setWidths: (scrollWidth: number, clientWidth: number) => void
}

/**
 * jsdom does not lay out text, so scrollWidth and clientWidth stay 0 and a
 * label never looks ellipsized. Call this inside a `describe` whose tests
 * expect a native title on a clipped label.
 */
export function mockEllipsizedLabels(
  scrollWidth = 200,
  clientWidth = 100
): EllipsizedLabelMock {
  const hooks = globalThis as Partial<{
    beforeEach: (fn: () => void) => void
    afterEach: (fn: () => void) => void
  }>
  if (!hooks.beforeEach || !hooks.afterEach) {
    throw new Error(
      "mockEllipsizedLabels() must run inside a vitest describe callback"
    )
  }

  let restore: (() => void) | undefined
  const setWidths = (
    nextScrollWidth: number,
    nextClientWidth: number
  ): void => {
    restore?.()
    restore = mockElementWidths(nextScrollWidth, nextClientWidth)
  }

  hooks.beforeEach(() => {
    setWidths(scrollWidth, clientWidth)
  })
  hooks.afterEach(() => {
    restore?.()
    restore = undefined
  })

  return { setWidths }
}

function mockElementWidths(
  scrollWidth: number,
  clientWidth: number
): () => void {
  const proto = HTMLElement.prototype
  const previous = {
    scrollWidth: Object.getOwnPropertyDescriptor(proto, "scrollWidth"),
    clientWidth: Object.getOwnPropertyDescriptor(proto, "clientWidth"),
  }

  Object.defineProperty(proto, "scrollWidth", {
    configurable: true,
    get: () => scrollWidth,
  })
  Object.defineProperty(proto, "clientWidth", {
    configurable: true,
    get: () => clientWidth,
  })

  return () => {
    for (const key of ["scrollWidth", "clientWidth"] as const) {
      const descriptor = previous[key]
      if (descriptor) {
        Object.defineProperty(proto, key, descriptor)
      } else {
        Reflect.deleteProperty(proto, key)
      }
    }
  }
}
