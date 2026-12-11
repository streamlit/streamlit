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

import { useContext } from "react"

import type { streamlit } from "@streamlit/protobuf"

import { type ButtonControlSize, mapProtoButtonSize } from "./buttonSize"
import { DefaultButtonSizeContext } from "./DefaultButtonSizeContext"

/**
 * Resolves a button-like control's size. An explicit size wins; an unspecified
 * size uses the nearest `DefaultButtonSizeContext` value, or `fallback` (the
 * element's standard height) when no parent sets one.
 */
export function useButtonControlSize(
  size: streamlit.ButtonLikeSize | null | undefined,
  fallback: ButtonControlSize = "large"
): ButtonControlSize {
  const parentDefault = useContext(DefaultButtonSizeContext)
  return mapProtoButtonSize(size, parentDefault ?? fallback)
}
