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

// We add some polyfills in order to support older browsers for the exports below
import "@streamlit/utils"
// These imports are each exported specifically in order to minimize public apis.
export type { LibConfig } from "@streamlit/connection"
export {
  AppRoot,
  BlockNode,
  ElementNode,
  TransientNode,
  type AppNode,
} from "./AppNode"
export {
  ContainerContentsWrapper,
  VerticalBlock,
} from "./components/core/Block/Block"
export type { BlockPropsWithoutWidth } from "./components/core/Block/Block"
export { default as ElementNodeRenderer } from "./components/core/Block/ElementNodeRenderer"
export type { ElementNodeRendererProps } from "./components/core/Block/ElementNodeRenderer"
export { BackendOperationContext } from "./components/core/BackendOperationContext"
export type { BackendOperationContextProps } from "./components/core/BackendOperationContext"
export { FormsContext } from "./components/core/FormsContext"
export type { FormsContextProps } from "./components/core/FormsContext"
export { default as IsDialogContext } from "./components/core/IsDialogContext"
export { default as IsSidebarContext } from "./components/core/IsSidebarContext"
export { LibConfigContext } from "./components/core/LibConfigContext"
export type { LibConfigContextProps } from "./components/core/LibConfigContext"
export { NavigationContext } from "./components/core/NavigationContext"
export type { NavigationContextProps } from "./components/core/NavigationContext"
export { PortalProvider } from "./components/core/Portal/PortalProvider"
export {
  INITIAL_SCRIPT_RUN_ID,
  ScriptRunContext,
} from "./components/core/ScriptRunContext"
export type { ScriptRunContextProps } from "./components/core/ScriptRunContext"
export { SidebarConfigContext } from "./components/core/SidebarConfigContext"
export type { SidebarConfigContextProps } from "./components/core/SidebarConfigContext"
export { SkillsInstallContext } from "./components/core/SkillsInstallContext"
export type { SkillsInstallContextProps } from "./components/core/SkillsInstallContext"
export { ThemeContext } from "./components/core/ThemeContext"
export type { ThemeContextProps } from "./components/core/ThemeContext"
export { default as ThemeProvider } from "./components/core/ThemeProvider"
export { ViewStateContext } from "./components/core/ViewStateContext"
export type { ViewStateContextProps } from "./components/core/ViewStateContext"
export { default as AlertElement } from "./components/elements/AlertElement/AlertElement"
export { default as StreamlitErrorCodeBlock } from "./components/elements/CodeBlock/StreamlitErrorCodeBlock"
export { hasOpenUserDialog } from "./components/elements/Dialog/Dialog"
export { overrideMapStyle } from "./components/elements/DeckGlJsonChart/mapStyleOverride"
export { handleFavicon } from "./components/elements/Favicon/Favicon"
export { default as TextElement } from "./components/elements/TextElement/TextElement"
export { toastQueue } from "./components/elements/Toast/toastQueue"
export type { StreamlitToastContent } from "./components/elements/Toast/toastQueue"
export { StreamlitToastItem } from "./components/elements/Toast/StreamlitToastItem"
export {
  getToastCardBrightness,
  getToastCardStyle,
  StyledMessageWrapper,
  StyledToastRegion,
  StyledToastWrapper,
} from "./components/elements/Toast/styled-components"
export {
  getOverlayZIndex,
  getPopoverContainerStyle,
} from "./components/shared/Base/styled-components"
export { getToggleTrackColor } from "./components/shared/Checkbox/toggleTrackStyles"
export {
  default as BaseButton,
  BaseButtonKind,
  BaseButtonSize,
} from "./components/shared/BaseButton/BaseButton"
export { default as BaseColorPicker } from "./components/shared/BaseColorPicker/BaseColorPicker"
export { default as UISelectbox } from "./components/shared/Dropdown/Selectbox"
export {
  DynamicIcon,
  isMaterialIcon,
} from "./components/shared/Icon/DynamicIcon"
export { EmojiIcon, default as Icon } from "./components/shared/Icon/Icon"
export {
  default as Modal,
  ModalBody,
  ModalButton,
  ModalFooter,
  ModalHeader,
} from "./components/shared/Modal/Modal"
export { getBareEmbedOverlayToolbarPadding } from "./components/shared/Toolbar/overlayToolbarSpacing"
export { CircularBuffer } from "./components/shared/Profiler/CircularBuffer"
export { Profiler } from "./components/shared/Profiler/Profiler"
export { default as CopyButton } from "./components/shared/CopyButton/CopyButton"
export { default as StreamlitMarkdown } from "./components/shared/StreamlitMarkdown/StreamlitMarkdown"
export {
  Placement,
  default as Tooltip,
} from "./components/shared/Tooltip/Tooltip"
export { WindowDimensionsContext } from "./components/shared/WindowDimensions"
export { WindowDimensionsProvider } from "./components/shared/WindowDimensions/Provider"
export type { WindowDimensions } from "./components/shared/WindowDimensions/useWindowDimensions"
export { useWindowDimensionsContext } from "./components/shared/WindowDimensions/useWindowDimensionsContext"
export { ComponentRegistry } from "./components/widgets/CustomComponent/ComponentRegistry"
export { Quiver } from "./dataframes/Quiver"
export { FileUploadClient } from "./FileUploadClient"
export {
  BackendOperationClient,
  CONNECTION_CLOSED_MESSAGE,
  getBackendOperationReason,
  REQUEST_TIMED_OUT_MESSAGE,
} from "./BackendOperationClient"
export type { BackendOperationClientProps } from "./BackendOperationClient"
export { useCopyToClipboard } from "./hooks/useCopyToClipboard"
export { useCrossOriginAttribute } from "./hooks/useCrossOriginAttribute"
export { useEmotionTheme } from "./hooks/useEmotionTheme"
export { useExecuteWhenChanged } from "./hooks/useExecuteWhenChanged"
export { useFloatingOverlay } from "./hooks/useFloatingOverlay"
export { useHoverSubmenu } from "./hooks/useHoverSubmenu"
export { useOverlayDismissal } from "./hooks/useOverlayDismissal"
export {
  ensureHotkeysFilterConfigured,
  isKeyboardEventFromEditableTarget,
} from "./hooks/useRegisterShortcut"
export { useRequiredContext } from "./hooks/useRequiredContext"
export {
  measureScrollbarGutterSize,
  useScrollbarGutterSize,
} from "./hooks/useScrollbarGutterSize"
export { useScrollToBottom } from "./hooks/useScrollToBottom"
export { default as useTimeout } from "./hooks/useTimeout"
export { default as HostCommunicationManager } from "./hostComm/HostCommunicationManager"
export {
  HOST_COMM_VERSION,
  IS_GUEST_TO_HOST_ECHO,
} from "./hostComm/HostCommunicationManager"
export type {
  AppConfig,
  DeployedAppMetadata,
  GuestToHostEnvelope,
  IGuestToHostMessage,
  IHostToGuestMessage,
  IMenuItem,
  IToolbarItem,
} from "./hostComm/types"
export {
  mockEndpoints,
  mockSessionInfo,
  mockSessionInfoProps,
} from "./mocks/mocks"
export { mockTheme } from "./mocks/mockTheme"
export { RootStyleProvider } from "./RootStyleProvider"
export { ScriptRunState } from "./ScriptRunState"
export { SessionInfo } from "./SessionInfo"
export {
  AUTO_THEME_NAME,
  convertRemToPx,
  createAutoTheme,
  createCustomThemes,
  createPresetThemes,
  createSidebarTheme,
  createTheme,
  CUSTOM_THEME_AUTO_NAME,
  CUSTOM_THEME_DARK_NAME,
  CUSTOM_THEME_LIGHT_NAME,
  CUSTOM_THEME_NAME,
  getCachedThemeSelection,
  getDefaultTheme,
  getHostSpecifiedTheme,
  getHostSpecifiedThemeOnly,
  getThemeSelectionFromThemeConfig,
  getSystemThemePreference,
  isPresetTheme,
  getPreferredTheme,
  mapCachedThemeSelectionToAvailableTheme,
  removeCachedTheme,
  setCachedThemeSelection,
  sortThemeInputKeys,
  toExportedTheme,
  toThemeInput,
} from "./theme/utils"
export {
  baseTheme,
  customTheme,
  darkTheme,
  lightTheme,
} from "./theme/themeConfigs"
export { globalStyles } from "./theme/globalStyles"
export { hasLightBackgroundColor } from "./theme/getColors"
export type {
  CachedTheme,
  EmotionTheme,
  IconSize,
  IconSizeProp,
  PresetThemeName,
  ThemeSelection,
  ThemeConfig,
} from "./theme/types"
export { default as emotionLightTheme } from "./theme/emotionLightTheme"
export { fonts } from "./theme/primitives/typography"
export { spacing } from "./theme/primitives/spacing"
export { ensureError } from "./util/ErrorHandling"
export { useIsOverflowing } from "./util/Hooks"
export { isMobile } from "./util/isMobile"
export { mark, measure } from "./util/performance/fns"
export type {
  StPerformanceMark,
  StPerformanceMetric,
} from "./util/performance/types"
export { LocalStore } from "./util/storageUtils"
export { getCrossOriginAttribute } from "./util/UriUtil"
export {
  extractPageNameFromPathName,
  generateUID,
  getElementId,
  getEmbedOptions,
  getEmbeddingIdClassName,
  getIFrameEnclosingApp,
  getLocaleLanguage,
  getQueryString,
  getScreencastTimestamp,
  getTimezone,
  getTimezoneOffset,
  getUrl,
  hashString,
  isDarkThemeInQueryParams,
  isEmbed,
  isInChildFrame,
  isLightThemeInQueryParams,
  isOembed,
  isPaddingDisplayed,
  isScrollingHidden,
  isToolbarDisplayed,
  makeElementWithInfoText,
  normalizeQueryString,
  notUndefined,
  overrideEmbedSearch,
  preserveEmbedQueryParams,
  setCookie,
} from "./util/utils"
export { createFormsData, WidgetStateManager } from "./WidgetStateManager"
export type { FormsData } from "./WidgetStateManager"
