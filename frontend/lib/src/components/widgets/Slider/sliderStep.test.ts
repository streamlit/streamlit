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

import {
  clampToBounds,
  fromTrackValue,
  sliderTrackMax,
  toTrackValue,
} from "./sliderStep"

// time.min .. time.max with a 15-minute step. time.max is 1µs short of 96 steps.
const TIME_MIN = 0
const TIME_MAX = 86_399_999_999
const TIME_STEP = 900_000_000
const TIME_TRACK_MAX = 86_400_000_000
const TIME_23_45 = 85_500_000_000

describe("sliderStep", () => {
  it("extends a time slider track to the next step and maps it back to max", () => {
    expect(sliderTrackMax(TIME_MIN, TIME_MAX, TIME_STEP)).toBe(TIME_TRACK_MAX)
    expect(toTrackValue(TIME_MAX, TIME_MAX, TIME_TRACK_MAX)).toBe(
      TIME_TRACK_MAX
    )
    expect(fromTrackValue(TIME_TRACK_MAX, TIME_MAX, TIME_TRACK_MAX)).toBe(
      TIME_MAX
    )
    expect(fromTrackValue(TIME_23_45, TIME_MAX, TIME_TRACK_MAX)).toBe(
      TIME_23_45
    )
  })

  it("maps the track end back to time.max for a year-2000 timestamp", () => {
    // Microseconds since the Unix epoch for 2000-01-01, which is how time
    // sliders are sent. A 1µs gap is only a few ULPs there, so the track end
    // must stay distinct from time.max.
    const min = Date.UTC(2000, 0, 1) * 1000
    const max = min + TIME_MAX
    const trackMax = sliderTrackMax(min, max, TIME_STEP)
    expect(trackMax).toBe(min + TIME_TRACK_MAX)
    expect(trackMax).not.toBe(max)
    expect(fromTrackValue(trackMax, max, trackMax)).toBe(max)
    expect(toTrackValue(max, max, trackMax)).toBe(trackMax)
    expect(fromTrackValue(min + TIME_23_45, max, trackMax)).toBe(
      min + TIME_23_45
    )
  })

  it("maps a 23:59 maximum back from the 24:00 track end", () => {
    const max = 86_340_000_000
    const trackMax = sliderTrackMax(TIME_MIN, max, TIME_STEP)
    expect(trackMax).toBe(TIME_TRACK_MAX)
    expect(fromTrackValue(trackMax, max, trackMax)).toBe(max)
    expect(toTrackValue(max, max, trackMax)).toBe(trackMax)
  })

  it("does not stretch a wide gap", () => {
    // 0..10 step 3 would move 9 from 90% of the track to 75%.
    expect(sliderTrackMax(0, 10, 3)).toBe(10)
    expect(fromTrackValue(9, 10, 10)).toBe(9)
    expect(toTrackValue(10, 10, 10)).toBe(10)
  })

  it("commits a small numeric remainder as max", () => {
    // 0..1000 step 3 ends at 999. The next step is 1002, within 1% of the
    // span, so the track end commits 1000. A wider gap stays on the last step.
    const trackMax = sliderTrackMax(0, 1000, 3)
    expect(trackMax).toBe(1002)
    expect(fromTrackValue(trackMax, 1000, trackMax)).toBe(1000)
    expect(fromTrackValue(999, 1000, trackMax)).toBe(999)
    expect(toTrackValue(1000, 1000, trackMax)).toBe(trackMax)
    expect(toTrackValue(999, 1000, trackMax)).toBe(999)
  })

  it("leaves a step-aligned span unchanged", () => {
    expect(sliderTrackMax(0, 10, 1)).toBe(10)
    expect(sliderTrackMax(0, 1, 0.1)).toBe(1)
  })

  it("does not stretch a max that is only a few ULPs past the last step", () => {
    // 0.1 * 3 lands just above 0.3. A 0.001 step is within 1% of that span,
    // so the track would extend to 0.301 without the tolerance.
    const max = 0.30000000000000004
    expect(max).not.toBe(0.3)
    expect(sliderTrackMax(0, max, 0.001)).toBe(max)
  })

  it.each([
    { name: "a value below min", values: [0.12], expected: [0.123] },
    { name: "a value above max", values: [1.0000000000000002], expected: [1] },
    {
      name: "a range past both bounds",
      values: [0.12, 1.1],
      expected: [0.123, 1],
    },
    { name: "a value within the bounds", values: [0.5], expected: [0.5] },
  ])("clamps $name to the bounds", ({ values, expected }) => {
    expect(clampToBounds(values, 0.123, 1)).toEqual(expected)
  })

  it.each([
    // Float error: React Aria snaps the lower thumb onto an upper thumb 1 ULP
    // below it.
    { values: [3.1, 3.0999999999999996], expected: [3.0999999999999996, 3.1] },
    // An off-grid range, (17, 21) with step 10, snaps to (20, 17).
    { values: [20, 17], expected: [17, 20] },
    { values: [17, 20], expected: [17, 20] },
  ])("orders the range $values", ({ values, expected }) => {
    expect(clampToBounds(values, -3.9, 100)).toEqual(expected)
  })
})
