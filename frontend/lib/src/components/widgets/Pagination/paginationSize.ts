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

import type { streamlit } from "@streamlit/protobuf"

import {
  type ButtonControlSize,
  mapProtoButtonSize,
} from "~lib/components/shared/BaseButton/buttonSize"
import type { EmotionTheme, IconSize } from "~lib/theme/types"

export interface PaginationSizeTokens {
  /** Height of a page button, which is also its minimum width. */
  height: string
  /** Horizontal padding of a page button. */
  paddingInline: string
  /** Size of the previous and next arrow icons. */
  iconSize: IconSize
}

/**
 * Resolves the public `size` preset into pagination dimensions. An unset size
 * renders as `"medium"`, the height pagination has without a preset, and the
 * heights match buttons with the same size.
 */
export function getPaginationSizeTokens(
  size: streamlit.ButtonLikeSize | null | undefined,
  theme: EmotionTheme
): PaginationSizeTokens {
  const controlSize: ButtonControlSize = mapProtoButtonSize(size, "medium")
  switch (controlSize) {
    case "small":
      return {
        height: theme.sizes.smallElementHeight,
        paddingInline: theme.spacing.xs,
        iconSize: "base",
      }
    case "large":
      return {
        height: theme.sizes.minElementHeight,
        paddingInline: theme.spacing.sm,
        iconSize: "lg",
      }
    default:
      return {
        height: theme.sizes.buttonHeightMedium,
        paddingInline: theme.spacing.sm,
        iconSize: "lg",
      }
  }
}
