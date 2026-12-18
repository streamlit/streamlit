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

import type { PropsWithChildren, ReactElement } from "react"

import { renderHook } from "@testing-library/react"

import { streamlit } from "@streamlit/protobuf"

import type { ButtonControlSize } from "./buttonSize"
import { DefaultButtonSizeContext } from "./DefaultButtonSizeContext"
import { useButtonControlSize } from "./useButtonControlSize"

const { ButtonLikeSize } = streamlit

function withDefault(
  size: ButtonControlSize | undefined
): (props: PropsWithChildren) => ReactElement {
  return function Wrapper({ children }: PropsWithChildren): ReactElement {
    return (
      <DefaultButtonSizeContext.Provider value={size}>
        {children}
      </DefaultButtonSizeContext.Provider>
    )
  }
}

describe("useButtonControlSize", () => {
  it.each([
    {
      name: "uses the standard size without a parent default",
      parentDefault: undefined,
      size: ButtonLikeSize.BUTTON_LIKE_SIZE_UNSPECIFIED,
      fallback: undefined,
      expected: "large",
    },
    {
      name: "uses the element's own fallback without a parent default",
      parentDefault: undefined,
      size: undefined,
      fallback: "medium",
      expected: "medium",
    },
    {
      name: "uses the parent default for an unspecified size",
      parentDefault: "xsmall",
      size: ButtonLikeSize.BUTTON_LIKE_SIZE_UNSPECIFIED,
      fallback: undefined,
      expected: "xsmall",
    },
    {
      name: "prefers the parent default over the element's fallback",
      parentDefault: "xsmall",
      size: null,
      fallback: "medium",
      expected: "xsmall",
    },
    {
      name: "lets an explicit size win over the parent default",
      parentDefault: "xsmall",
      size: ButtonLikeSize.BUTTON_LIKE_SIZE_SMALL,
      fallback: undefined,
      expected: "small",
    },
    {
      name: "lets an explicit large size win over the parent default",
      parentDefault: "xsmall",
      size: ButtonLikeSize.BUTTON_LIKE_SIZE_LARGE,
      fallback: undefined,
      expected: "large",
    },
  ] satisfies {
    name: string
    parentDefault: ButtonControlSize | undefined
    size: streamlit.ButtonLikeSize | null | undefined
    fallback: ButtonControlSize | undefined
    expected: ButtonControlSize
  }[])("$name", ({ parentDefault, size, fallback, expected }) => {
    const { result } = renderHook(() => useButtonControlSize(size, fallback), {
      wrapper: withDefault(parentDefault),
    })

    expect(result.current).toBe(expected)
  })
})
