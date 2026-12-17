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
  patchThemeFromOverride,
} from "~lib/theme/patchThemeFromOverride"
import { isPresetTheme } from "~lib/theme/utils"

interface ScopedThemeProviderProps {
  override: ThemeOverride.$Properties
  children: ReactNode
}

/**
 * Nested Emotion theme provider for a container's `theme` override. It patches
 * the nearest Emotion theme: the page theme at the top, the sidebar's theme
 * inside the sidebar, and the enclosing scope's theme inside a nested scope.
 */
export function ScopedThemeProvider({
  override,
  children,
}: ScopedThemeProviderProps): ReactElement {
  const parentTheme = useEmotionTheme()
  const { availableThemes, activeTheme } = useContext(ThemeContext)

  // The explicit-`base` path and the light and dark flip need the page's themes.
  // A host-pushed theme is only the active theme, never in `availableThemes`.
  const pageThemes = useMemo(
    () =>
      isPresetTheme(activeTheme)
        ? availableThemes
        : [
            ...availableThemes.filter(
              theme => theme.name !== activeTheme.name
            ),
            activeTheme,
          ],
    [availableThemes, activeTheme]
  )

  // A rerun decodes the block again, so the override's identity changes even
  // when its values do not. Key the memo on its contents.
  const overrideKey = isEmptyThemeOverride(override)
    ? ""
    : JSON.stringify({ base: override.base ?? null, values: override.values })
  const theme = useMemo(
    () =>
      overrideKey === ""
        ? parentTheme
        : patchThemeFromOverride(override, parentTheme, pageThemes),
    // `override` is covered by `overrideKey`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [overrideKey, parentTheme, pageThemes]
  )

  // An empty override still renders the provider, so the tree has the same
  // shape with and without a theme.
  return <ThemeProvider theme={theme}>{children}</ThemeProvider>
}
