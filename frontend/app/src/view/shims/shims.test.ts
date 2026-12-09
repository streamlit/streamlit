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

import { afterEach, describe, expect, it } from "vitest"

import { graphviz } from "./d3-graphviz"
import { init, time } from "./echarts"

describe("shims of the view", () => {
  afterEach(() => {
    globalThis.__stVendor = undefined
  })

  it("forward the echarts exports to the loaded library", () => {
    globalThis.__stVendor = {
      echarts: {
        init: (name: string) => `init ${name}`,
        time: { format: () => "formatted" },
      },
    }

    expect(init("dom" as never)).toBe("init dom")
    expect(time.format(0, "{yyyy}", false)).toBe("formatted")
  })

  it("fail with a message while echarts has not loaded", () => {
    expect(() => time.format(0, "{yyyy}", false)).toThrow(
      "ECharts has not loaded."
    )
  })

  it("forward graphviz to the loaded library", () => {
    globalThis.__stVendor = {
      "d3-graphviz": { graphviz: (selector: string) => `graph ${selector}` },
    }

    expect(graphviz("#chart")).toBe("graph #chart")
  })

  it("fail with a message while graphviz has not loaded", () => {
    expect(() => graphviz("#chart")).toThrow("Graphviz has not loaded.")
  })
})
