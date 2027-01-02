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

import { memo, type ReactElement } from "react"

import type { InputSizeTokens } from "~lib/components/shared/InputSize/inputSize"

import {
  StyledPlaceholderContainerDiv,
  StyledPlaceholderDotsDiv,
} from "./styled-components"

const Placeholder = ({ size }: { size?: InputSizeTokens }): ReactElement => {
  return (
    <StyledPlaceholderContainerDiv $size={size}>
      <StyledPlaceholderDotsDiv />
    </StyledPlaceholderContainerDiv>
  )
}

export default memo(Placeholder)
