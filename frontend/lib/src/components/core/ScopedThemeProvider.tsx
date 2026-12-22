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

import { type ReactElement, type ReactNode, useContext, useMemo } from "react"

import type { ThemeOverride } from "@streamlit/protobuf"

import { ThemeContext } from "~lib/components/core/ThemeContext"
import ThemeProvider from "~lib/components/core/ThemeProvider"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import {
  isEmptyThemeOverride,
  resolveThemeOverride,
  type ThemeOverrideSurfaceFlags,
} from "~lib/theme/patchThemeFromOverride"

interface ScopedThemeProviderProps {
  override: ThemeOverride.$Properties
  /** Renders the scope's contents, given the surface styles to paint. */
  children: (surface: ThemeOverrideSurfaceFlags) => ReactNode
}

/**
 * Nested Emotion theme provider for a container's `theme` override. It patches
 * the nearest Emotion theme: the page theme at the top, the sidebar's theme
 * inside the sidebar, and the enclosing scope's theme inside a nested scope.
 * An empty override passes the parent theme through the same provider, so a
 * container that gains or loses a theme keeps its contents mounted.
 */
export function ScopedThemeProvider({
  override,
  children,
}: ScopedThemeProviderProps): ReactElement {
  const parentTheme = useEmotionTheme()
  const { activeTheme, availableThemes } = useContext(ThemeContext)

  // A rerun decodes the block again, so the override's identity changes even
  // when its values don't. The memo keys on its contents instead, which
  // `JSON.stringify` writes in field order through the decoded message's
  // `toJSON`, omitting unset fields.
  const overrideKey = isEmptyThemeOverride(override)
    ? ""
    : JSON.stringify(override)
  const { theme, surface } = useMemo(
    () =>
      resolveThemeOverride(override, parentTheme, {
        activeTheme,
        availableThemes,
      }),
    // `override` is covered by `overrideKey`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [overrideKey, parentTheme, activeTheme, availableThemes]
  )

  return <ThemeProvider theme={theme}>{children(surface)}</ThemeProvider>
}
