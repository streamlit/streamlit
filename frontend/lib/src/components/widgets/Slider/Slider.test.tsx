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

import { act, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

import {
  LabelVisibility as LabelVisibilityProto,
  Slider as SliderProto,
} from "@streamlit/protobuf"

import * as UseResizeObserver from "~lib/hooks/useResizeObserver"
import { render } from "~lib/test_util"
import { withTimezones } from "~lib/util/withTimezones"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import Slider, { type Props } from "./Slider"

const getProps = (
  elementProps: Partial<SliderProto> = {},
  props: Partial<Props> = {}
): Props => ({
  element: SliderProto.create({
    id: "1",
    label: "Label",
    format: "%d",
    default: [5],
    min: 0,
    max: 10,
    step: 1,
    options: [],
    ...elementProps,
  }),
  width: 600,
  disabled: false,
  widgetMgr: new WidgetStateManager({
    sendRerunBackMsg: vi.fn(),
    formsDataChanged: vi.fn(),
  }),
  ...props,
})

const triggerChangeEvent = async (
  element: HTMLElement,
  key: "ArrowLeft" | "ArrowRight" | "Home" | "End"
): Promise<void> => {
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
  act(() => {
    element.focus()
  })
  await user.keyboard(`{${key}}`)
}

describe("Slider widget", () => {
  vi.useFakeTimers()

  beforeEach(() => {
    vi.clearAllMocks()
    vi.clearAllTimers()

    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [250],
    })
  })

  it("shows a label", () => {
    const props = getProps()
    render(<Slider {...props} />)

    const widgetLabel = screen.queryByText(`${props.element.label}`)
    expect(widgetLabel).toBeInTheDocument()
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when hidden", () => {
    const props = getProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.HIDDEN,
      },
    })
    render(<Slider {...props} />)
    expect(screen.getByTestId("stWidgetLabel")).toHaveStyle(
      "visibility: hidden"
    )
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when collapsed", () => {
    const props = getProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED,
      },
    })
    render(<Slider {...props} />)
    expect(screen.getByTestId("stWidgetLabel")).toHaveStyle("display: none")
  })

  it("sets widget value on mount", () => {
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

    render(<Slider {...props} />)

    expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
      props.element.id,
      [5],
      { formId: props.element.formId, fragmentId: undefined, fromUser: false }
    )
  })

  it("can pass fragmentId to setDoubleArrayValue", () => {
    const props = getProps(undefined, { fragmentId: "myFragmentId" })
    vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

    render(<Slider {...props} />)

    expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
      props.element.id,
      [5],
      {
        formId: props.element.formId,
        fragmentId: "myFragmentId",
        fromUser: false,
      }
    )
  })

  it.each([
    { label: "single", value: [8] },
    { label: "range", value: [2, 7] },
  ])("applies a $label value set by the backend", ({ value }) => {
    const props = getProps({ default: value.map(() => 5) })
    const { rerender } = render(<Slider {...props} />)
    vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

    rerender(
      <Slider
        {...props}
        element={SliderProto.create({
          ...props.element,
          value,
          setValue: true,
        })}
      />
    )

    expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
      props.element.id,
      value,
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: false,
      }
    )
    const sliders = screen.getAllByRole("slider")
    value.forEach((v, i) => {
      expect(sliders[i]).toHaveAttribute("value", `${v}`)
    })
    expect(props.widgetMgr.setDoubleArrayValue).not.toHaveBeenCalledWith(
      props.element.id,
      props.element.default,
      expect.anything()
    )
  })

  describe("Single value", () => {
    it("renders without crashing", () => {
      const props = getProps()
      render(<Slider {...props} />)

      const slider = screen.getByTestId("stSlider")
      expect(slider).toBeInTheDocument()
      expect(slider).toHaveClass("stSlider")
    })

    it("displays a thumb value", () => {
      const props = getProps()
      render(<Slider {...props} />)

      expect(screen.getAllByTestId("stSliderThumbValue")).toHaveLength(1)
    })

    it("has the correct value", () => {
      const props = getProps()
      render(<Slider {...props} />)

      const slider = screen.getByRole("slider")
      expect(slider).toHaveAttribute(
        "aria-valuetext",
        String(props.element.default)
      )
      // React Aria uses native HTML attributes on <input type="range"> instead of
      // explicit aria-valuemin/max attributes.
      expect(slider).toHaveAttribute("min", `${props.element.min}`)
      expect(slider).toHaveAttribute("max", `${props.element.max}`)
    })

    it("handles value changes", async () => {
      const props = getProps()

      render(<Slider {...props} />)
      vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

      const slider = screen.getByRole("slider")

      await triggerChangeEvent(slider, "ArrowRight")

      expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [6],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )

      expect(slider).toHaveAttribute("value", "6")
    })

    it("resets its value when form is cleared", async () => {
      // Create a widget in a clearOnSubmit form
      const props = getProps({ formId: "form" })
      props.widgetMgr.setFormSubmitBehaviors("form", true)

      render(<Slider {...props} />)

      vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

      const slider = screen.getByRole("slider")

      await triggerChangeEvent(slider, "ArrowRight")

      expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenLastCalledWith(
        props.element.id,
        [6],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )

      expect(slider).toHaveAttribute("value", "6")

      act(() => {
        // "Submit" the form
        props.widgetMgr.submitForm("form", undefined)
      })

      // Our widget should be reset, and the widgetMgr should be updated
      expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenLastCalledWith(
        props.element.id,
        props.element.default,
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )

      expect(slider).toHaveAttribute("value", "5")
    })
    it("does not commit keyboard changes when disabled", async () => {
      const props = getProps(undefined, { disabled: true })
      render(<Slider {...props} />)
      vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

      const slider = screen.getByRole("slider")
      expect(slider).toBeDisabled()

      await triggerChangeEvent(slider, "ArrowRight")

      expect(props.widgetMgr.setDoubleArrayValue).not.toHaveBeenCalled()
      expect(slider).toHaveAttribute("value", "5")
    })

    it.each([
      { format: "%d", min: "0", max: "10", thumb: "5" },
      { format: "%0.2f", min: "0.00", max: "10.00", thumb: "5.00" },
      { format: "$%d", min: "$0", max: "$10", thumb: "$5" },
      { format: "dollar", min: "$0", max: "$10", thumb: "$5" },
    ])(
      "formats the thumb and min/max labels with format $format",
      ({ format, min, max, thumb }) => {
        render(<Slider {...getProps({ format })} />)

        const tickBar = screen.getByTestId("stSliderTickBar")
        expect(within(tickBar).getByText(min)).toBeVisible()
        expect(within(tickBar).getByText(max)).toBeVisible()
        expect(screen.getByTestId("stSliderThumbValue")).toHaveTextContent(
          thumb
        )
        expect(screen.getByRole("slider")).toHaveAttribute(
          "aria-valuetext",
          thumb
        )
      }
    )

    it("keeps the cents of every label of a fractional-step dollar slider", () => {
      render(
        <Slider
          {...getProps({ format: "dollar", default: [2.5], step: 0.5 })}
        />
      )

      const tickBar = screen.getByTestId("stSliderTickBar")
      expect(within(tickBar).getByText("$0.00")).toBeVisible()
      expect(within(tickBar).getByText("$10.00")).toBeVisible()
      expect(within(tickBar).queryByText("$10")).not.toBeInTheDocument()
      expect(screen.getByTestId("stSliderThumbValue")).toHaveTextContent(
        /^\$2\.50$/
      )
    })
  })

  describe("Tick bar visibility", () => {
    it("is hidden by default and becomes visible on hover", async () => {
      const props = getProps()
      render(<Slider {...props} />)

      const tickBar = screen.getByTestId("stSliderTickBar")
      expect(tickBar).toHaveStyle("opacity: var(--slider-focused, 0)")

      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      const sliderContainer = screen.getByTestId("stSlider")
      await user.hover(sliderContainer)
      // Use waitFor since the tickbar has an animation:
      await waitFor(() => expect(tickBar).toBeVisible())

      await user.unhover(sliderContainer)
      await waitFor(() =>
        expect(tickBar).toHaveStyle("opacity: var(--slider-focused, 0)")
      )
    })

    it("sets data-focus-visible on thumb when focused via keyboard", async () => {
      const props = getProps()
      render(<Slider {...props} />)

      // Tab-navigate to focus the slider thumb via keyboard.
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      await user.tab()

      // React Aria sets [data-focus-visible] when focus arrives via keyboard.
      // This attribute activates the --slider-focused CSS variable on StyledSlider
      // (via :focus-within:has(:focus-visible)), which transitions the tick bar
      // from opacity:0 to opacity:1. The full visual transition is verified by E2E.
      const focusedElement = document.querySelector("[data-focus-visible]")
      expect(focusedElement).toBeInTheDocument()
    })

    // Note: the "becomes visible while dragging via keyboard" test is not applicable
    // with React Aria because RA fires onChange and onChangeEnd synchronously in the
    // same keydown handler, so isDragging is true→false in the same React batch.
  })

  describe("Range value", () => {
    it("renders without crashing", () => {
      const props = getProps({ default: [1, 9] })
      render(<Slider {...props} />)

      const sliders = screen.getAllByRole("slider")
      expect(sliders).toHaveLength(2)
    })

    it("displays 2 thumb values", () => {
      const props = getProps({ default: [1, 9] })
      render(<Slider {...props} />)

      expect(screen.getAllByTestId("stSliderThumbValue")).toHaveLength(2)
    })

    it("gives each thumb a differentiated aria-label", () => {
      const props = getProps({ default: [1, 9] })
      render(<Slider {...props} />)

      const sliders = screen.getAllByRole("slider")
      expect(sliders[0]).toHaveAttribute(
        "aria-label",
        `${props.element.label} — start`
      )
      expect(sliders[1]).toHaveAttribute(
        "aria-label",
        `${props.element.label} — end`
      )
    })

    it("has the correct value", () => {
      const props = getProps({ default: [1, 9] })
      render(<Slider {...props} />)

      const sliders = screen.getAllByRole("slider")
      // React Aria uses native HTML attributes on <input type="range">.
      // First slider - max is constrained to the current value of second slider
      expect(sliders[0]).toHaveAttribute(
        "aria-valuetext",
        `${props.element.default[0]}`
      )
      expect(sliders[0]).toHaveAttribute("min", `${props.element.min}`)
      expect(sliders[0]).toHaveAttribute("max", `${props.element.default[1]}`)

      // Second slider - min is constrained to the current value of first slider
      expect(sliders[1]).toHaveAttribute(
        "aria-valuetext",
        `${props.element.default[1]}`
      )
      expect(sliders[1]).toHaveAttribute("min", `${props.element.default[0]}`)
      expect(sliders[1]).toHaveAttribute("max", `${props.element.max}`)
    })

    describe("value should be within bounds", () => {
      it("start > end", async () => {
        const props = getProps({ default: [5, 5] })
        render(<Slider {...props} />)

        const firstSlider = screen.getAllByRole("slider")[0]
        await triggerChangeEvent(firstSlider, "ArrowRight")

        expect(screen.getAllByRole("slider")[0]).toHaveAttribute("value", "5")
      })

      it("start < min", async () => {
        const props = getProps({ default: [0, 10] })
        render(<Slider {...props} />)

        const firstSlider = screen.getAllByRole("slider")[0]
        await triggerChangeEvent(firstSlider, "ArrowLeft")

        expect(firstSlider).toHaveAttribute("value", "0")
      })

      it("start > max", async () => {
        const props = getProps({ default: [10] })
        render(<Slider {...props} />)

        const slider = screen.getByRole("slider")
        await triggerChangeEvent(slider, "ArrowRight")

        expect(slider).toHaveAttribute("value", "10")
      })

      it("end < min", async () => {
        const props = getProps({ default: [0] })
        render(<Slider {...props} />)

        const slider = screen.getByRole("slider")
        await triggerChangeEvent(slider, "ArrowLeft")

        expect(slider).toHaveAttribute("value", "0")
      })

      it("end > max", async () => {
        const props = getProps({ default: [0, 10] })
        render(<Slider {...props} />)

        const secondSlider = screen.getAllByRole("slider")[1]
        await triggerChangeEvent(secondSlider, "ArrowRight")

        expect(secondSlider).toHaveAttribute("value", "10")
      })
    })

    it("handles value changes", async () => {
      const props = getProps({ default: [1, 9] })

      render(<Slider {...props} />)
      vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

      const sliders = screen.getAllByRole("slider")

      await triggerChangeEvent(sliders[1], "ArrowRight")

      expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [1, 10],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
      expect(sliders[0]).toHaveAttribute("value", "1")
      expect(sliders[1]).toHaveAttribute("value", "10")
    })

    it("moves only the start thumb when it is changed via keyboard", async () => {
      const props = getProps({ default: [1, 9] })

      render(<Slider {...props} />)
      vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

      const sliders = screen.getAllByRole("slider")

      await triggerChangeEvent(sliders[0], "ArrowLeft")

      expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [0, 9],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
      expect(sliders[0]).toHaveAttribute("value", "0")
      expect(sliders[1]).toHaveAttribute("value", "9")
      // The end thumb's lower bound follows the start thumb.
      expect(sliders[1]).toHaveAttribute("min", "0")
    })
  })

  describe("Values React Aria rounds past a bound", () => {
    it.each([
      // React Aria rounds 0.123 to 0.12 for a 0.1 step, and the last step
      // below 0.9996 to 1.
      { key: "Home", min: 0.123, max: 1, rounded: 0.12, expected: 0.123 },
      { key: "End", min: 0, max: 0.9996, rounded: 1, expected: 0.9996 },
    ] as const)(
      "commits $expected, not $rounded, for $key",
      async ({ key, min, max, rounded, expected }) => {
        const props = getProps({
          dataType: SliderProto.DataType.FLOAT,
          format: "%0.4f",
          default: [0.5],
          min,
          max,
          step: 0.1,
        })
        render(<Slider {...props} />)
        vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

        await triggerChangeEvent(screen.getByRole("slider"), key)

        expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
          props.element.id,
          [expected],
          expect.objectContaining({ fromUser: true })
        )
        expect(props.widgetMgr.setDoubleArrayValue).not.toHaveBeenCalledWith(
          props.element.id,
          [rounded],
          expect.anything()
        )
        expect(screen.getByTestId("stSliderThumbValue")).toHaveTextContent(
          expected.toFixed(4)
        )
      }
    )

    it("commits max when a whole step passes it by float error", async () => {
      // From -0.8999999999999999, one step lands on 0.10000000000000009.
      const props = getProps({
        dataType: SliderProto.DataType.FLOAT,
        format: "%0.1f",
        default: [-0.8999999999999999],
        min: -3.9,
        max: 0.1,
        step: 1,
      })
      render(<Slider {...props} />)
      vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

      await triggerChangeEvent(screen.getByRole("slider"), "ArrowRight")

      expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
        props.element.id,
        [0.1],
        expect.objectContaining({ fromUser: true })
      )
      expect(props.widgetMgr.setDoubleArrayValue).not.toHaveBeenCalledWith(
        props.element.id,
        [0.10000000000000009],
        expect.anything()
      )
    })

    it("leaves select_slider indices as they are", async () => {
      const props = getProps({
        default: [0, 1],
        min: 0,
        max: 2,
        format: "%s",
        type: SliderProto.Type.SELECT_SLIDER,
        options: ["red", "orange", "yellow"],
      })
      render(<Slider {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      await triggerChangeEvent(screen.getAllByRole("slider")[0], "End")

      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["orange", "orange"],
        expect.objectContaining({ fromUser: true })
      )
    })
  })

  describe("Thumb value label positioning", () => {
    const SLIDER_WIDTH = 200
    const THUMB_WIDTH = 20
    const LABEL_WIDTH = 30

    const createRect = (left: number, width: number): DOMRect => ({
      left,
      right: left + width,
      width,
      x: left,
      top: 0,
      bottom: 0,
      height: 0,
      y: 0,
      toJSON: () => ({}),
    })

    /**
     * Mocks element geometry so the slider spans [0, SLIDER_WIDTH] and each
     * thumb is centered on the given midpoint.
     */
    const mockLayout = (thumbMidpoints: number[]): void => {
      vi.spyOn(
        HTMLElement.prototype,
        "getBoundingClientRect"
      ).mockImplementation(function getRect(this: HTMLElement): DOMRect {
        if (this.dataset.testid === "stSlider") {
          return createRect(0, SLIDER_WIDTH)
        }

        const thumbValues = screen.queryAllByTestId("stSliderThumbValue")
        if (thumbValues.includes(this)) {
          return createRect(0, LABEL_WIDTH)
        }

        const thumbIndex = thumbValues.findIndex(
          thumbValue => thumbValue.parentElement === this
        )
        if (thumbIndex >= 0) {
          const midpoint = thumbMidpoints[thumbIndex] ?? 0
          return createRect(midpoint - THUMB_WIDTH / 2, THUMB_WIDTH)
        }

        return createRect(0, 0)
      })
    }

    const getLabelOffsets = (): { left: string; right: string }[] =>
      screen.getAllByTestId("stSliderThumbValue").map(thumbValue => ({
        left: thumbValue.style.left,
        right: thumbValue.style.right,
      }))

    afterEach(() => {
      vi.restoreAllMocks()
    })

    it.each([
      {
        description: "shifts the label right at the left edge",
        midpoint: 0,
        expected: { left: "10px", right: "" },
      },
      {
        description: "shifts the label left at the right edge",
        midpoint: SLIDER_WIDTH,
        expected: { left: "", right: "10px" },
      },
      {
        description: "keeps the label centered away from the edges",
        midpoint: SLIDER_WIDTH / 2,
        expected: { left: "", right: "" },
      },
    ])("$description", ({ midpoint, expected }) => {
      mockLayout([midpoint])
      render(<Slider {...getProps()} />)

      expect(getLabelOffsets()).toEqual([expected])
    })

    it.each([
      {
        description:
          "only shifts the overflowing label when range thumbs are far apart",
        value: [1, 9],
        midpoints: [5, 160],
        expected: [
          { left: "5px", right: "" },
          { left: "", right: "" },
        ],
      },
      {
        description:
          "places labels on the outer sides of close thumbs when there is room",
        value: [4, 6],
        midpoints: [90, 110],
        expected: [
          { left: "", right: "20px" },
          { left: "20px", right: "" },
        ],
      },
      {
        description:
          "places the end label after the start label near the left edge",
        value: [1, 2],
        midpoints: [15, 35],
        expected: [
          { left: "", right: "" },
          { left: "29px", right: "" },
        ],
      },
      {
        description:
          "places the start label before the end label near the right edge",
        value: [1, 2],
        midpoints: [165, 185],
        expected: [
          { left: "", right: "29px" },
          { left: "", right: "" },
        ],
      },
    ])("$description", ({ value, midpoints, expected }) => {
      mockLayout(midpoints)
      render(<Slider {...getProps({ default: value })} />)

      expect(getLabelOffsets()).toEqual(expected)
    })
  })

  describe("Datetime slider", () => {
    withTimezones(() => {
      const DAYS_IN_MICROS = 24 * 60 * 60 * 1000 * 1000
      const WEEK_IN_MICROS = 7 * DAYS_IN_MICROS

      it.each([
        {
          label: "DATETIME",
          dataType: SliderProto.DataType.DATETIME,
          max: 4 * WEEK_IN_MICROS,
          step: DAYS_IN_MICROS,
          format: "YYYY-MM-DD",
          expected: "1970-01-01",
        },
        {
          label: "DATE",
          dataType: SliderProto.DataType.DATE,
          max: 4 * WEEK_IN_MICROS,
          step: DAYS_IN_MICROS,
          format: "YYYY-MM-DD",
          expected: "1970-01-01",
        },
        {
          label: "TIME",
          dataType: SliderProto.DataType.TIME,
          max: DAYS_IN_MICROS,
          step: 60 * 1_000_000,
          format: "HH:mm",
          expected: "00:00",
        },
      ])(
        "formats $label values",
        ({ dataType, max, step, format, expected }) => {
          const props = getProps({
            // The default value should be divisible by step.
            // Otherwise, we get a warning from `react-range`.
            default: [0],
            min: 0,
            max,
            step,
            format,
            dataType,
          })
          render(<Slider {...props} />)

          expect(screen.getByTestId("stSliderThumbValue")).toHaveTextContent(
            expected
          )
        }
      )
    })

    it("reaches time.max from the end of a 15-minute time slider", async () => {
      // time.max is 1µs short of 96 steps of 15 minutes, so the last on-grid
      // step is 23:45 unless the track end is mapped back to time.max.
      const timeMax = 86_399_999_999
      const props = getProps({
        id: "time-max",
        dataType: SliderProto.DataType.TIME,
        format: "HH:mm",
        min: 0,
        max: timeMax,
        step: 900_000_000,
        default: [43_200_000_000],
      })
      vi.spyOn(props.widgetMgr, "setDoubleArrayValue")
      render(<Slider {...props} />)

      expect(screen.getByTestId("stSliderThumbValue")).toHaveTextContent(
        "12:00"
      )
      await triggerChangeEvent(screen.getByRole("slider"), "End")

      expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenLastCalledWith(
        props.element.id,
        [timeMax],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: true,
        }
      )
      expect(props.widgetMgr.setDoubleArrayValue).not.toHaveBeenCalledWith(
        props.element.id,
        [85_500_000_000],
        expect.anything()
      )
      expect(screen.getByTestId("stSliderThumbValue")).toHaveTextContent(
        "23:59"
      )
    })
  })

  describe("Options prop", () => {
    it("renders without crashing", () => {
      const props = getProps({
        default: [1],
        min: 0,
        max: 6,
        format: "%s",
        options: [
          "red",
          "orange",
          "yellow",
          "green",
          "blue",
          "indigo",
          "violet",
        ],
      })
      render(<Slider {...props} />)

      expect(screen.getByRole("slider")).toBeDefined()
    })

    it("sets aria-valuetext correctly", () => {
      const props = getProps({
        default: [1],
        min: 0,
        max: 6,
        format: "%s",
        options: [
          "red",
          "orange",
          "yellow",
          "green",
          "blue",
          "indigo",
          "violet",
        ],
      })
      render(<Slider {...props} />)
      const slider = screen.getByRole("slider")
      expect(slider).toHaveAttribute("aria-valuetext", "orange")
    })

    it("updates aria-valuetext correctly", async () => {
      const originalProps = {
        default: [1],
        min: 0,
        max: 6,
        format: "%s",
        options: [
          "red",
          "orange",
          "yellow",
          "green",
          "blue",
          "indigo",
          "violet",
        ],
      }
      const props = getProps(originalProps)
      render(<Slider {...props} />)

      const slider = screen.getByRole("slider")
      await triggerChangeEvent(slider, "ArrowRight")

      expect(slider).toHaveAttribute("aria-valuetext", "yellow")
    })

    it("sets aria-valuetext correctly for a range", () => {
      const props = getProps({
        default: [1, 4],
        min: 0,
        max: 6,
        format: "%s",
        options: [
          "red",
          "orange",
          "yellow",
          "green",
          "blue",
          "indigo",
          "violet",
        ],
      })
      render(<Slider {...props} />)
      const sliders = screen.getAllByRole("slider")
      expect(sliders[0]).toHaveAttribute("aria-valuetext", "orange")
      expect(sliders[1]).toHaveAttribute("aria-valuetext", "blue")
    })

    it("sets widget value on mount using setStringArrayValue", () => {
      const props = getProps({
        default: [1],
        min: 0,
        max: 6,
        format: "%s",
        type: SliderProto.Type.SELECT_SLIDER,
        options: [
          "red",
          "orange",
          "yellow",
          "green",
          "blue",
          "indigo",
          "violet",
        ],
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")
      vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

      render(<Slider {...props} />)

      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["orange"],
        {
          formId: props.element.formId,
          fragmentId: undefined,
          fromUser: false,
        }
      )
      // Negative assertion: setDoubleArrayValue should NOT be called for select_slider
      expect(props.widgetMgr.setDoubleArrayValue).not.toHaveBeenCalled()
    })

    it("recomputes select_slider indices when options change", () => {
      const widgetMgr = new WidgetStateManager({
        sendRerunBackMsg: vi.fn(),
        formsDataChanged: vi.fn(),
      })
      const getSelectSliderProps = (options: string[]): Props =>
        getProps(
          {
            default: [1],
            min: 0,
            max: options.length - 1,
            format: "%s",
            type: SliderProto.Type.SELECT_SLIDER,
            options,
          },
          { widgetMgr }
        )

      const { rerender } = render(
        <Slider {...getSelectSliderProps(["a", "b", "c"])} />
      )
      expect(screen.getByTestId("stSliderThumbValue")).toHaveTextContent("b")

      rerender(<Slider {...getSelectSliderProps(["b", "a", "c", "d"])} />)

      expect(screen.getByTestId("stSliderThumbValue")).toHaveTextContent("b")
    })

    it("handles value changes with setStringArrayValue", async () => {
      const props = getProps({
        default: [1],
        min: 0,
        max: 6,
        format: "%s",
        type: SliderProto.Type.SELECT_SLIDER,
        options: [
          "red",
          "orange",
          "yellow",
          "green",
          "blue",
          "indigo",
          "violet",
        ],
      })

      render(<Slider {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const slider = screen.getByRole("slider")
      await triggerChangeEvent(slider, "ArrowRight")

      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["yellow"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("handles range value changes with setStringArrayValue", async () => {
      const props = getProps({
        default: [1, 4],
        min: 0,
        max: 6,
        format: "%s",
        type: SliderProto.Type.SELECT_SLIDER,
        options: [
          "red",
          "orange",
          "yellow",
          "green",
          "blue",
          "indigo",
          "violet",
        ],
      })

      render(<Slider {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      const sliders = screen.getAllByRole("slider")
      await triggerChangeEvent(sliders[1], "ArrowRight")

      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["orange", "indigo"],
        { formId: props.element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("reads rawValue from proto when available", () => {
      const props = getProps({
        default: [0],
        min: 0,
        max: 6,
        format: "%s",
        type: SliderProto.Type.SELECT_SLIDER,
        options: [
          "red",
          "orange",
          "yellow",
          "green",
          "blue",
          "indigo",
          "violet",
        ],
        rawValue: ["yellow"],
        setValue: true, // Indicates backend is sending the current value
      })

      render(<Slider {...props} />)
      const slider = screen.getByRole("slider")
      // rawValue is "yellow" which is at index 2
      // React Aria uses native HTML `value` attribute on <input type="range">
      expect(slider).toHaveAttribute("value", "2")
      expect(slider).toHaveAttribute("aria-valuetext", "yellow")
      // Negative assertion: should NOT use the default index (0)
      expect(slider).not.toHaveAttribute("value", "0")
      expect(slider).not.toHaveAttribute("aria-valuetext", "red")
    })

    it("reads a shared label as the server does", () => {
      const shared = {
        min: 0,
        max: 3,
        format: "%s",
        type: SliderProto.Type.SELECT_SLIDER,
        options: ["Jan", "Feb", "Jan", "Feb"],
        setValue: true,
      }
      const range = { ...shared, default: [0, 3], rawValue: ["Feb", "Jan"] }
      const { unmount } = render(<Slider {...getProps(range)} />)

      // The lower end takes the first "Feb", the upper end the last "Jan".
      const sliders = screen.getAllByRole("slider")
      expect(sliders[0]).toHaveAttribute("value", "1")
      expect(sliders[1]).toHaveAttribute("value", "2")
      expect(sliders[1]).toHaveAttribute("aria-valuetext", "Jan")
      expect(sliders[1]).not.toHaveAttribute("value", "0")
      unmount()

      // A single value takes the last "Jan" too.
      const single = { ...shared, default: [0], rawValue: ["Jan"] }
      render(<Slider {...getProps(single)} />)
      expect(screen.getByRole("slider")).toHaveAttribute("value", "2")
    })

    it("falls back to the default option when the backend sends no rawValue", () => {
      const props = getProps({
        default: [3],
        min: 0,
        max: 4,
        format: "%s",
        type: SliderProto.Type.SELECT_SLIDER,
        options: ["red", "orange", "yellow", "green", "blue"],
        rawValue: [],
        setValue: true,
      })
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      render(<Slider {...props} />)

      const slider = screen.getByRole("slider")
      expect(slider).toHaveAttribute("value", "3")
      expect(slider).toHaveAttribute("aria-valuetext", "green")
      expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        props.element.id,
        ["green"],
        expect.objectContaining({ fromUser: false })
      )
      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalledWith(
        props.element.id,
        ["red"],
        expect.anything()
      )
    })

    it("restores the committed option from WidgetStateManager on remount", async () => {
      const props = getProps({
        default: [0, 1],
        min: 0,
        max: 4,
        format: "%s",
        type: SliderProto.Type.SELECT_SLIDER,
        options: ["red", "orange", "yellow", "green", "blue"],
      })

      const { unmount } = render(<Slider {...props} />)
      await triggerChangeEvent(screen.getAllByRole("slider")[1], "ArrowRight")
      expect(props.widgetMgr.getStringArrayValue(props.element)).toEqual([
        "red",
        "yellow",
      ])
      unmount()

      render(<Slider {...props} />)

      const sliders = screen.getAllByRole("slider")
      expect(sliders[0]).toHaveAttribute("aria-valuetext", "red")
      expect(sliders[1]).toHaveAttribute("aria-valuetext", "yellow")
      expect(sliders[1]).not.toHaveAttribute("aria-valuetext", "orange")
    })
  })

  describe("no-op interactions", () => {
    it.each([
      { key: "ArrowLeft", start: 0 },
      { key: "Home", start: 0 },
      { key: "End", start: 10 },
    ] as const)(
      "does not commit or rerun when $key leaves the value at $start",
      async ({ key, start }) => {
        const sendRerunBackMsg = vi.fn()
        const props = getProps(
          { default: [start] },
          {
            widgetMgr: new WidgetStateManager({
              sendRerunBackMsg,
              formsDataChanged: vi.fn(),
            }),
          }
        )
        render(<Slider {...props} />)
        vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

        const slider = screen.getByRole("slider")
        await triggerChangeEvent(slider, key)
        act(() => {
          vi.runOnlyPendingTimers()
        })

        expect(props.widgetMgr.setDoubleArrayValue).not.toHaveBeenCalled()
        expect(sendRerunBackMsg).not.toHaveBeenCalled()
        expect(slider).toHaveAttribute("value", `${start}`)

        // A real change still commits and reruns.
        await triggerChangeEvent(
          slider,
          start === 0 ? "ArrowRight" : "ArrowLeft"
        )
        act(() => {
          vi.runOnlyPendingTimers()
        })

        expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
          props.element.id,
          [start === 0 ? 1 : 9],
          expect.objectContaining({ fromUser: true })
        )
        expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
      }
    )

    it("does not commit a select_slider value that is already stored", async () => {
      const props = getProps({
        default: [0],
        min: 0,
        max: 2,
        format: "%s",
        type: SliderProto.Type.SELECT_SLIDER,
        options: ["red", "orange", "yellow"],
      })
      render(<Slider {...props} />)
      vi.spyOn(props.widgetMgr, "setStringArrayValue")

      await triggerChangeEvent(screen.getByRole("slider"), "ArrowLeft")

      expect(props.widgetMgr.setStringArrayValue).not.toHaveBeenCalled()
    })

    it("commits a select_slider pick that matches stale indices after the options change", async () => {
      const widgetMgr = new WidgetStateManager({
        sendRerunBackMsg: vi.fn(),
        formsDataChanged: vi.fn(),
      })
      const getSelectSliderProps = (options: string[]): Props =>
        getProps(
          {
            default: [1],
            min: 0,
            max: options.length - 1,
            format: "%s",
            type: SliderProto.Type.SELECT_SLIDER,
            options,
          },
          { widgetMgr }
        )

      // "b" is stored at index 1, then moves to index 0 with the new options.
      const { rerender } = render(
        <Slider {...getSelectSliderProps(["a", "b", "c"])} />
      )
      rerender(<Slider {...getSelectSliderProps(["b", "a", "c"])} />)
      vi.spyOn(widgetMgr, "setStringArrayValue")

      // Index 1 is now "a", a real change even though the index matches.
      await triggerChangeEvent(screen.getByRole("slider"), "ArrowRight")

      expect(widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
        "1",
        ["a"],
        expect.objectContaining({ fromUser: true })
      )
      expect(widgetMgr.setStringArrayValue).not.toHaveBeenCalledWith(
        "1",
        ["b"],
        expect.anything()
      )
    })
  })
})

describe("Slider query param binding", () => {
  it("registers query param binding for numeric slider when queryParamKey is set", () => {
    const props = getProps({
      queryParamKey: "my_slider",
      type: SliderProto.Type.SLIDER,
    })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<Slider {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_slider",
      "double_array_value",
      props.element.default,
      false,
      "repeated"
    )
  })

  it("registers query param binding for select_slider with urlDefault strings", () => {
    const props = getProps({
      queryParamKey: "my_select_slider",
      type: SliderProto.Type.SELECT_SLIDER,
      options: ["red", "green", "blue"],
      default: [0],
    })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<Slider {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_select_slider",
      "string_array_value",
      ["red"],
      false,
      "repeated"
    )
  })

  it("registers query param binding for range select_slider with urlDefault strings", () => {
    const props = getProps({
      queryParamKey: "my_range_slider",
      type: SliderProto.Type.SELECT_SLIDER,
      options: ["small", "medium", "large"],
      default: [0, 2],
    })
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<Slider {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).toHaveBeenCalledWith(
      props.element.id,
      "my_range_slider",
      "string_array_value",
      ["small", "large"],
      false,
      "repeated"
    )
  })

  it("unregisters query param binding on unmount", () => {
    const props = getProps({
      queryParamKey: "my_slider",
    })
    const unregisterSpy = vi.spyOn(
      props.widgetMgr,
      "unregisterQueryParamBinding"
    )

    const { unmount } = render(<Slider {...props} />)

    unregisterSpy.mockClear()

    unmount()

    expect(props.widgetMgr.unregisterQueryParamBinding).toHaveBeenCalledWith(
      props.element.id
    )
  })

  it("does not register query param binding when queryParamKey is not set", () => {
    const props = getProps()
    vi.spyOn(props.widgetMgr, "registerQueryParamBinding")

    render(<Slider {...props} />)

    expect(props.widgetMgr.registerQueryParamBinding).not.toHaveBeenCalled()
  })
})

describe("on_change='ignore' mode", () => {
  it("passes triggerRerun: false when ignoreRerun is true", async () => {
    const props = getProps({ ignoreRerun: true })
    vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

    render(<Slider {...props} />)

    const slider = screen.getByRole("slider")
    await triggerChangeEvent(slider, "ArrowRight")

    expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
      props.element.id,
      [6],
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
  })

  it("does not pass triggerRerun when ignoreRerun is false", async () => {
    const props = getProps({ ignoreRerun: false })
    vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

    render(<Slider {...props} />)

    const slider = screen.getByRole("slider")
    await triggerChangeEvent(slider, "ArrowRight")

    expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
      props.element.id,
      [6],
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
      }
    )
  })

  it("forwards triggerRerun: false inside a form", async () => {
    const props = getProps({
      ignoreRerun: true,
      formId: "testForm",
    })
    vi.spyOn(props.widgetMgr, "setDoubleArrayValue")

    render(<Slider {...props} />)

    const slider = screen.getByRole("slider")
    await triggerChangeEvent(slider, "ArrowRight")

    expect(props.widgetMgr.setDoubleArrayValue).toHaveBeenCalledWith(
      props.element.id,
      [6],
      {
        formId: "testForm",
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
  })

  it("passes triggerRerun: false for select_slider with setStringArrayValue", async () => {
    const props = getProps({
      ignoreRerun: true,
      default: [1],
      min: 0,
      max: 6,
      format: "%s",
      type: SliderProto.Type.SELECT_SLIDER,
      options: [
        "red",
        "orange",
        "yellow",
        "green",
        "blue",
        "indigo",
        "violet",
      ],
    })
    vi.spyOn(props.widgetMgr, "setStringArrayValue")

    render(<Slider {...props} />)

    const slider = screen.getByRole("slider")
    await triggerChangeEvent(slider, "ArrowRight")

    expect(props.widgetMgr.setStringArrayValue).toHaveBeenCalledWith(
      props.element.id,
      ["yellow"],
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
  })
})
