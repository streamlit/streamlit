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

import { Suspense } from "react"

import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

import Plot from "./reactPlotlyCompat"

vi.mock("react-plotly.js", () => ({
  // A CommonJS module can come wrapped in nested defaults.
  default: { default: () => <div data-testid="plot" /> },
}))

describe("reactPlotlyCompat", () => {
  it("loads react-plotly.js when the plot first renders", async () => {
    render(
      <Suspense fallback={<div data-testid="loading" />}>
        <Plot data={[]} layout={{}} />
      </Suspense>
    )

    expect(screen.getByTestId("loading")).toBeVisible()
    expect(await screen.findByTestId("plot")).toBeVisible()
  })
})
