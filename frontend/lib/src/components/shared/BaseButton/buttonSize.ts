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

import { streamlit } from "@streamlit/protobuf"

/** Public button size preset after protobuf default resolution. */
export type ButtonControlSize = "xsmall" | "small" | "medium" | "large"

/**
 * Maps the protobuf size to the public preset used by button-like elements.
 * `UNSPECIFIED` resolves to `unspecifiedSize`, the standard height of the
 * element. An explicit `LARGE` always resolves to `"large"`.
 */
export function mapProtoButtonSize(
  size: streamlit.ButtonLikeSize | null | undefined,
  unspecifiedSize: ButtonControlSize = "large"
): ButtonControlSize {
  switch (size) {
    case streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_XSMALL:
      return "xsmall"
    case streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_SMALL:
      return "small"
    case streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_MEDIUM:
      return "medium"
    case streamlit.ButtonLikeSize.BUTTON_LIKE_SIZE_LARGE:
      return "large"
    default:
      return unspecifiedSize
  }
}
