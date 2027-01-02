/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

import { screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { lighten } from "color2k"
import { getLogger } from "loglevel"
import { logger, parse, type Spec as VgSpec, View, Warn } from "vega"
import embed from "vega-embed"
import { expressionInterpreter } from "vega-interpreter"
import {
  compile,
  type TopLevelSpec,
  version as vegaLiteVersion,
} from "vega-lite"

import {
  LabelVisibility as LabelVisibilityProto,
  Metric as MetricProto,
  streamlit,
} from "@streamlit/protobuf"

import {
  FlexContext,
  type IFlexContext,
} from "~lib/components/core/Layout/FlexContext"
import { Direction } from "~lib/components/core/Layout/utils"
import ThemeProvider from "~lib/components/core/ThemeProvider"
import { loadVegaEmbed } from "~lib/components/elements/ArrowVegaLiteChart/loadVegaEmbed"
import { pruneRedundantDomainFields } from "~lib/components/elements/ArrowVegaLiteChart/pruneRedundantDomainFields"
import {
  getLastTooltipRuleTextColor,
  normalizeCssColor,
} from "~lib/components/elements/ArrowVegaLiteChart/testUtils"
import { useCalculatedDimensions } from "~lib/hooks/useCalculatedDimensions"
import { mockTheme } from "~lib/mocks/mockTheme"
import { render } from "~lib/test_util"
import { darkTheme, lightTheme } from "~lib/theme/themeConfigs"

import Metric, { getMetricChartSpec, type MetricProps } from "./Metric"

/**
 * Schema URL matching the installed vega-lite major version. vega-embed warns
 * when a spec declares a different major.
 */
const EXPECTED_VEGA_LITE_SCHEMA = `https://vega.github.io/schema/vega-lite/v${
  vegaLiteVersion.split(".")[0]
}.json`

// Mock vega-embed
vi.mock("vega-embed", () => ({
  default: vi.fn(),
}))

// Record when Metric loads Vega. The spy calls through to the real loader,
// which then imports the mocked vega-embed.
vi.mock("~lib/components/elements/ArrowVegaLiteChart/loadVegaEmbed", {
  spy: true,
})

// Mock useCalculatedDimensions hook
vi.mock("~lib/hooks/useCalculatedDimensions", () => ({
  useCalculatedDimensions: vi.fn(),
}))

const getProps = (elementProps: Partial<MetricProto> = {}): MetricProps => ({
  element: MetricProto.create({
    color: MetricProto.MetricColor.RED,
    direction: MetricProto.MetricDirection.UP,
    delta: "test",
    ...elementProps,
  }),
})

/**
 * Runs a compiled sparkline spec headlessly and returns the number of
 * "Infinite extent" warnings on the first run and over a hover-in and
 * hover-out, which set and clear the `hoverParam` selection.
 */
async function countInfiniteExtentWarnings(
  vgSpec: VgSpec,
  hoverParam: string
): Promise<number[]> {
  const warn = vi.fn()
  const view = new View(parse(vgSpec), {
    renderer: "none",
    logger: Object.assign(logger(Warn), { warn }),
  })
  const count = (): number =>
    warn.mock.calls.filter(([message]) =>
      String(message).includes("Infinite extent")
    ).length
  try {
    await view.runAsync()
    const firstRun = count()
    // Hover the point at x = 1, then move away.
    const fields = view.signal(`${hoverParam}_tuple_fields`)
    view.insert(`${hoverParam}_store`, [{ fields, values: [1] }])
    await view.runAsync()
    view.remove(`${hoverParam}_store`, () => true)
    await view.runAsync()
    return [firstRun, count() - firstRun]
  } finally {
    view.finalize()
  }
}

interface SceneNode {
  name?: string
  items?: SceneNode[]
  defined?: boolean
  datum?: { y: number | null }
}

/**
 * Returns what the sparkline's main mark draws for each of its items: the
 * item's y value, or "gap" for a line or area point that breaks the path.
 */
function getDrawnValues(view: View): Array<number | null | "gap"> {
  const items: SceneNode[] = []
  const visit = (node: SceneNode): void => {
    if (node.name?.endsWith("_mark_marks") === true) {
      items.push(...(node.items ?? []))
    } else {
      node.items?.forEach(visit)
    }
  }
  // Vega's typings omit the scenegraph's `root` group.
  visit((view.scenegraph() as unknown as { root: SceneNode }).root)
  return items.map(item =>
    item.defined === false ? "gap" : (item.datum?.y ?? null)
  )
}

describe("Metric element", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    // Default mock implementation for useCalculatedDimensions
    vi.mocked(useCalculatedDimensions).mockReturnValue({
      width: 200,
      height: 100,
      elementRef: { current: null },
    })
  })

  it("renders metric as expected", () => {
    const props = getProps()
    render(<Metric {...props} />)
    const metricElement = screen.getByTestId("stMetric")
    expect(metricElement).toBeVisible()
    expect(metricElement).toHaveClass("stMetric")
  })

  it("unwraps fenced code in truncated metric labels so the metric stays one line", () => {
    const props = getProps({ label: "```\nfenced code\n```" })
    render(<Metric {...props} />)

    expect(screen.queryByTestId("stMarkdownPre")).not.toBeInTheDocument()
    expect(screen.getByTestId("stMetricLabel")).toHaveTextContent(
      /fenced code/
    )
    expect(
      screen
        .getByTestId("stMetricLabel")
        .querySelector("[data-testid='stMarkdownContainer']")
    ).toHaveStyle({ "white-space": "nowrap" })
  })

  it("renders metric label as expected", () => {
    const props = getProps()
    render(<Metric {...props} />)

    expect(screen.getByTestId("stMetricLabel")).toHaveTextContent(
      props.element.label
    )
  })

  it("pass labelVisibility prop to StyledMetricLabelText correctly when hidden", () => {
    const props = getProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.HIDDEN,
      },
    })
    render(<Metric {...props} />)
    expect(screen.getByTestId("stMetricLabel")).toHaveAttribute(
      "visibility",
      String(LabelVisibilityProto.LabelVisibilityOptions.HIDDEN)
    )
  })

  it("pass labelVisibility prop to StyledMetricLabelText correctly when collapsed", () => {
    const props = getProps({
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED,
      },
    })
    render(<Metric {...props} />)
    expect(screen.getByTestId("stMetricLabel")).toHaveAttribute(
      "visibility",
      String(LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED)
    )
  })

  it("renders direction icon based on props - red/up", () => {
    const props = getProps()
    render(<Metric {...props} />)
    expect(screen.getByTestId("stMetricDeltaIcon-Up")).toBeVisible()
  })

  it("renders direction icon based on props - green/down", () => {
    const props = getProps({
      color: MetricProto.MetricColor.GREEN,
      direction: MetricProto.MetricDirection.DOWN,
    })
    render(<Metric {...props} />)
    expect(screen.getByTestId("stMetricDeltaIcon-Down")).toBeVisible()
  })

  it("renders no text and icon based on props", () => {
    const props = getProps({
      color: MetricProto.MetricColor.GRAY,
      direction: MetricProto.MetricDirection.NONE,
      delta: "",
    })
    render(<Metric {...props} />)
    expect(screen.queryByTestId("stMetricDeltaIcon")).not.toBeInTheDocument()
    expect(screen.queryByTestId("stMetricDelta")).not.toBeInTheDocument()
  })

  it("renders correct gray based on props", () => {
    const props = getProps({
      color: MetricProto.MetricColor.GRAY,
      direction: MetricProto.MetricDirection.NONE,
    })
    render(<Metric {...props} />)
    expect(screen.getByTestId("stMetricDelta")).toHaveStyle(
      `color: ${mockTheme.emotion.colors.grayTextColor}`
    )
    expect(screen.getByTestId("stMetricDelta")).toHaveStyle(
      `background-color: ${mockTheme.emotion.colors.grayBackgroundColor}`
    )
  })

  it("renders correct green based on props", () => {
    const props = getProps({
      color: MetricProto.MetricColor.GREEN,
      direction: MetricProto.MetricDirection.DOWN,
    })
    render(<Metric {...props} />)
    expect(screen.getByTestId("stMetricDelta")).toHaveStyle(
      `color: ${mockTheme.emotion.colors.greenTextColor}`
    )
    expect(screen.getByTestId("stMetricDelta")).toHaveStyle(
      `background-color: ${mockTheme.emotion.colors.greenBackgroundColor}`
    )
  })

  it("renders correct red based on props", () => {
    const props = getProps()
    render(<Metric {...props} />)
    // Assert literal values so the test doesn't only compare the theme against itself.
    expect(mockTheme.emotion.colors.redTextColor).toBe("#9E303B")
    expect(mockTheme.emotion.colors.redBackgroundColor).toBe("#FFF1F2")
    expect(screen.getByTestId("stMetricDelta")).toHaveStyle(
      `color: ${mockTheme.emotion.colors.redTextColor}`
    )
    expect(screen.getByTestId("stMetricDelta")).toHaveStyle(
      `background-color: ${mockTheme.emotion.colors.redBackgroundColor}`
    )
  })

  it("should render TooltipIcon if help text provided", () => {
    const props = getProps({ help: "help text" })
    render(<Metric {...props} />)
    const tooltip = screen.getByTestId("stTooltipIcon")
    expect(tooltip).toBeInTheDocument()
  })

  it("renders without border by default", () => {
    const props = getProps()
    render(<Metric {...props} />)
    expect(screen.getByTestId("stMetric")).toHaveStyle("border: none;")
  })

  describe("print layout", () => {
    /** The CSS rules of an element's own emotion classes. */
    const rulesOf = (element: HTMLElement): string => {
      const classes = [...element.classList].filter(
        cls => cls.includes("emotion-cache") || cls.startsWith("css-")
      )
      expect(classes).not.toHaveLength(0)
      return [...document.querySelectorAll("style")]
        .map(style => style.textContent ?? "")
        .join("\n")
        .split("}")
        .filter(rule => classes.some(cls => rule.includes(`.${cls}`)))
        .join("}")
    }

    it("wraps the card's text and shrinks the value by its character count", () => {
      render(<Metric {...getProps({ body: "$48.6M", showBorder: true })} />)

      const cardRules = rulesOf(screen.getByTestId("stMetric"))
      expect(cardRules).toContain("@media print")
      expect(cardRules).toContain("text-overflow:clip")
      expect(cardRules).toContain("overflow-wrap:anywhere")

      // The figure shrinks to fit a narrower printed card, estimated from
      // its six characters, without measuring it in JavaScript.
      const valueRules = rulesOf(screen.getByTestId("stMetricValue"))
      expect(valueRules).toContain("container-type:inline-size")
      expect(valueRules).toContain(
        "font-size:min(1em, calc(100cqi / (6 * 0.6)))"
      )
      expect(valueRules).not.toContain(".stMarkdownEllipsis p")
    })

    it("does not scale an empty value", () => {
      render(<Metric {...getProps({ body: "" })} />)

      expect(rulesOf(screen.getByTestId("stMetricValue"))).not.toContain(
        "@media print"
      )
    })

    it.each([
      [
        "wraps the value of a content-width metric",
        new streamlit.WidthConfig({ useContent: true }),
        false,
        false,
      ],
      [
        "wraps the value of a stretch metric in a content-width container",
        new streamlit.WidthConfig({ useStretch: true }),
        true,
        false,
      ],
      [
        "shrinks the value of a fixed-width metric in a content-width container",
        new streamlit.WidthConfig({ pixelWidth: 200 }),
        true,
        true,
      ],
    ])(
      "%s when printing",
      (_name, widthConfig, inContentWidthContainer, isScaled) => {
        const flexContext: IFlexContext = {
          direction: Direction.HORIZONTAL,
          isInHorizontalLayout: true,
          isDirectlyInColumn: false,
          isInRoot: false,
          isInContentWidthContainer: inContentWidthContainer,
        }
        render(
          <FlexContext.Provider value={flexContext}>
            <Metric
              {...getProps({ body: "$48.6M" })}
              widthConfig={widthConfig}
            />
          </FlexContext.Provider>
        )

        // A size container would zero the value's intrinsic width and
        // collapse a card that is sized by its value.
        const valueRules = rulesOf(screen.getByTestId("stMetricValue"))
        expect(valueRules.includes("container-type:inline-size")).toBe(
          isScaled
        )
        expect(valueRules.includes("100cqi")).toBe(isScaled)
      }
    )
  })

  it("renders with border if passed", () => {
    const props = getProps({ showBorder: true })
    render(<Metric {...props} />)

    const expectedBorder = `${mockTheme.emotion.sizes.borderWidth} solid ${mockTheme.emotion.colors.borderColor}`
    expect(screen.getByTestId("stMetric")).toHaveStyle(
      `border: ${expectedBorder}`
    )
  })

  describe("elevated", () => {
    /** jsdom drops the space between the layers of a multi-layer shadow. */
    const normalizeShadow = (shadow: string): string =>
      shadow.replaceAll(/,\s*/g, ",")

    it("has no shadow or fill unless elevated", () => {
      render(<Metric {...getProps({ showBorder: true })} />)

      const metric = screen.getByTestId("stMetric")
      expect(getComputedStyle(metric).boxShadow).toBe("")
      expect(metric).not.toHaveStyle({
        backgroundColor: mockTheme.emotion.colors.bgColor,
      })
    })

    it.each([
      ["outlined", { showBorder: true }],
      ["elevated", { elevated: true }],
    ])(
      "sets overflow-x: hidden and overflow-y: auto on %s metrics",
      (_, props) => {
        render(<Metric {...getProps(props)} />)

        expect(screen.getByTestId("stMetric")).toHaveStyle({
          overflowX: "hidden",
          overflowY: "auto",
        })
      }
    )

    it("draws the card shadow and theme background in a light theme", () => {
      render(<Metric {...getProps({ elevated: true })} />)

      const metric = screen.getByTestId("stMetric")
      expect(normalizeShadow(getComputedStyle(metric).boxShadow)).toBe(
        normalizeShadow(mockTheme.emotion.shadows.card)
      )
      expect(metric).toHaveStyle({
        backgroundColor: mockTheme.emotion.colors.bgColor,
        borderRadius: mockTheme.emotion.radii.default,
      })
    })

    it.each([
      ["without an outline", false, "transparent"],
      ["with an outline", true, mockTheme.emotion.colors.borderColor],
    ])(
      "pads an elevated metric %s like a bordered one",
      (_name, showBorder, borderColor) => {
        render(<Metric {...getProps({ elevated: true, showBorder })} />)

        expect(screen.getByTestId("stMetric")).toHaveStyle(
          `border: ${mockTheme.emotion.sizes.borderWidth} solid ${borderColor}`
        )
        expect(screen.getByTestId("stMetricLabel").parentElement).toHaveStyle({
          padding: `calc(${mockTheme.emotion.spacing.lg} - ${mockTheme.emotion.sizes.borderWidth})`,
        })
      }
    )

    it("lightens the background in a dark theme", () => {
      render(
        <ThemeProvider theme={darkTheme.emotion}>
          <Metric {...getProps({ elevated: true })} />
        </ThemeProvider>
      )

      const metric = screen.getByTestId("stMetric")
      expect(normalizeShadow(getComputedStyle(metric).boxShadow)).toBe(
        normalizeShadow(darkTheme.emotion.shadows.card)
      )
      expect(metric).toHaveStyle({
        backgroundColor: lighten(darkTheme.emotion.colors.bgColor, 0.05),
      })
    })

    it("uses the lightened dark-theme background in the sparkline spec", async () => {
      vi.mocked(embed).mockResolvedValue({
        finalize: vi.fn(),
      } as unknown as Awaited<ReturnType<typeof embed>>)

      render(
        <ThemeProvider theme={darkTheme.emotion}>
          <Metric
            {...getProps({
              elevated: true,
              chartData: [1, 2, 3],
              chartType: MetricProto.ChartType.LINE,
            })}
          />
        </ThemeProvider>
      )

      await waitFor(() => {
        expect(vi.mocked(embed)).toHaveBeenCalled()
      })
      const [, spec] = vi.mocked(embed).mock.calls[0]
      expect((spec as TopLevelSpec).config?.background).toBe(
        lighten(darkTheme.emotion.colors.bgColor, 0.05)
      )
    })
  })

  // Metric value font styling tests
  describe("Metric value font styling", () => {
    it("applies default font-weight when theme does not specify metricValueFontWeight", () => {
      const props = getProps({ body: "123" })
      render(<Metric {...props} />)

      // Default fontWeight should be 400 (normal) from theme fontWeights
      expect(screen.getByTestId("stMetricValue")).toHaveStyle(
        "font-weight: 400"
      )
    })

    it("applies font-size to metric value text", () => {
      const props = getProps({ body: "123" })
      render(<Metric {...props} />)

      // Default font-size should be metricValueFontSize (2.25rem) from theme fontSizes
      expect(screen.getByTestId("stMetricValue")).toHaveStyle(
        "font-size: 2.25rem"
      )
    })
  })

  // Markdown support tests
  describe("Markdown support", () => {
    const markdownCases = [
      {
        name: "bold",
        markdown: "**bold text**",
        expectedText: "bold text",
        expectedElements: ["strong"],
      },
      {
        name: "italic",
        markdown: "*italic text*",
        expectedText: "italic text",
        expectedElements: ["em"],
      },
      {
        name: "inline code",
        markdown: "`code text`",
        expectedText: "code text",
        expectedElements: ["code"],
      },
      {
        name: "combined bold and italic",
        markdown: "***bold italic***",
        expectedText: "bold italic",
        expectedElements: ["strong", "em"],
      },
    ]

    it.each(markdownCases)(
      "renders $name markdown in metric value",
      ({ markdown, expectedText, expectedElements }) => {
        const props = getProps({ body: markdown })
        render(<Metric {...props} />)

        const valueElement = screen.getByTestId("stMetricValue")
        expectedElements.forEach(element => {
          expect(valueElement.querySelector(element)).toBeVisible()
        })
        expect(valueElement).toHaveTextContent(expectedText)
      }
    )

    it.each(markdownCases)(
      "renders $name markdown in delta",
      ({ markdown, expectedText, expectedElements }) => {
        const props = getProps({ delta: markdown })
        render(<Metric {...props} />)

        const deltaElement = screen.getByTestId("stMetricDelta")
        expectedElements.forEach(element => {
          expect(deltaElement.querySelector(element)).toBeVisible()
        })
        expect(deltaElement).toHaveTextContent(expectedText)
      }
    )

    it.each(["body", "delta"] as const)(
      "does not render raw HTML in %s",
      field => {
        const props = getProps({ [field]: "<b>html text</b>" })
        render(<Metric {...props} />)

        const testId = field === "body" ? "stMetricValue" : "stMetricDelta"
        const element = screen.getByTestId(testId)
        // HTML should be escaped, not rendered as bold
        expect(element.querySelector("b")).toBeNull()
        expect(element).toHaveTextContent("<b>html text</b>")
      }
    )
  })

  // Format parameter tests
  describe("Format parameter", () => {
    it("formats value with %.2f format to exact decimal places", () => {
      const props = getProps({ body: "1234.5678", format: "%.2f" })
      render(<Metric {...props} />)

      expect(screen.getByTestId("stMetricValue").textContent).toBe("1234.57")
    })

    it.each([
      { value: "1234567", format: "compact", contains: ["M"] },
      { value: "-1234567", format: "compact", contains: ["-"] },
      { value: "1234.56", format: "dollar", contains: ["$"] },
      { value: "0.5", format: "percent", contains: ["50", "%"] },
    ])(
      "formats value '$value' with format '$format'",
      ({ value, format, contains }) => {
        const props = getProps({ body: value, format })
        render(<Metric {...props} />)

        const valueElement = screen.getByTestId("stMetricValue")
        contains.forEach(text => {
          expect(valueElement.textContent).toContain(text)
        })
      }
    )

    it("drops the cents of whole dollar amounts but keeps them otherwise", () => {
      const props = getProps({
        body: "55680",
        delta: "12.5",
        format: "dollar",
      })
      render(<Metric {...props} />)

      expect(screen.getByTestId("stMetricValue")).toHaveTextContent(
        /^\$55,680$/
      )
      expect(screen.getByTestId("stMetricDelta")).toHaveTextContent("$12.50")
    })

    it("formats numeric delta with compact format", () => {
      const props = getProps({ delta: "1000", format: "compact" })
      render(<Metric {...props} />)

      const deltaElement = screen.getByTestId("stMetricDelta")
      expect(deltaElement.textContent).not.toBe("1000")
    })

    it.each([
      { field: "body", value: "70 °F", testId: "stMetricValue" },
      { field: "delta", value: "+5%", testId: "stMetricDelta" },
      { field: "body", value: "—", testId: "stMetricValue" },
      { field: "body", value: "$100", testId: "stMetricValue" },
    ])(
      "does not format non-numeric $field '$value'",
      ({ field, value, testId }) => {
        const props = getProps({ [field]: value, format: "compact" })
        render(<Metric {...props} />)

        expect(screen.getByTestId(testId).textContent).toBe(value)
      }
    )

    it("does not format when format is empty", () => {
      const props = getProps({ body: "1234567", format: "" })
      render(<Metric {...props} />)

      expect(screen.getByTestId("stMetricValue").textContent).toBe("1234567")
    })

    it("falls back to original value when format is invalid", () => {
      // "%d %d" expects two arguments, which will cause formatNumber to throw
      const props = getProps({ body: "1234", delta: "100", format: "%d %d" })
      render(<Metric {...props} />)

      // Should fall back to unformatted values instead of crashing
      expect(screen.getByTestId("stMetricValue").textContent).toBe("1234")
      expect(screen.getByTestId("stMetricDelta").textContent).toBe("100")
    })
  })

  // Chart feature tests
  describe("Chart feature", () => {
    const mockFinalize = vi.fn()

    beforeEach(() => {
      vi.mocked(embed).mockResolvedValue({
        finalize: mockFinalize,
      } as unknown as Awaited<ReturnType<typeof embed>>)
    })

    it("renders chart when chartData is provided", () => {
      const props = getProps({
        chartData: [1, 2, 3, 4, 5],
        chartType: MetricProto.ChartType.LINE,
      })
      render(<Metric {...props} />)

      // The container holds the chart's height before Vega draws into it.
      expect(screen.getByTestId("stMetricChart")).toBeVisible()
      expect(screen.getByTestId("stMetricChart")).toHaveStyle({
        minHeight: "3.5rem",
      })
    })

    it("caps a sparkline to the card when printing", () => {
      const props = getProps({
        showBorder: true,
        chartData: [1, 3, 2],
        chartType: MetricProto.ChartType.LINE,
      })
      render(<Metric {...props} />)

      expect(screen.getByTestId("stMetricChart")).toBeVisible()
      const css = [...document.querySelectorAll("style")]
        .map(style => style.textContent ?? "")
        .join("\n")
      expect(css).toMatch(/@media print\{[^}]*max-width:100%/)
      expect(css).toMatch(/@media print\{[^}]*\.vega-embed/)
    })

    it("does not render chart when chartData is empty", () => {
      const props = getProps({
        chartData: [],
        chartType: MetricProto.ChartType.LINE,
      })
      render(<Metric {...props} />)

      expect(screen.queryByTestId("stMetricChart")).not.toBeInTheDocument()
    })

    it("does not render chart when chartData is not provided", () => {
      const props = getProps()
      render(<Metric {...props} />)

      expect(screen.queryByTestId("stMetricChart")).not.toBeInTheDocument()
    })

    it("calls vega-embed when chart data is provided and width is available", async () => {
      const chartData = [1, 2, 3, 4, 5]
      const props = getProps({
        chartData,
        chartType: MetricProto.ChartType.LINE,
      })

      render(<Metric {...props} />)

      await waitFor(() => {
        expect(vi.mocked(embed)).toHaveBeenCalledWith(
          expect.any(HTMLElement),
          expect.objectContaining({
            data: {
              values: chartData.map((value, index) => ({
                x: index,
                y: value,
              })),
            },
          }),
          expect.objectContaining({
            actions: false,
            renderer: "svg",
            ast: true,
            defaultStyle: false,
            tooltip: expect.objectContaining({
              disableDefaultStyle: true,
              theme: "custom",
            }),
          })
        )
      })
    })

    it("re-embeds and finalizes after chartData is cleared then restored", async () => {
      const chartData = [1, 2, 3, 4, 5]
      const withChart = getProps({
        chartData,
        chartType: MetricProto.ChartType.LINE,
      })
      const withoutChart = getProps({
        chartData: [],
        chartType: MetricProto.ChartType.LINE,
      })
      const { rerender } = render(<Metric {...withChart} />)

      await waitFor(() => {
        expect(vi.mocked(embed)).toHaveBeenCalledTimes(1)
      })

      rerender(<Metric {...withoutChart} />)
      expect(screen.queryByTestId("stMetricChart")).not.toBeInTheDocument()
      await waitFor(() => {
        expect(mockFinalize).toHaveBeenCalledTimes(1)
      })

      rerender(<Metric {...withChart} />)

      await waitFor(() => {
        expect(vi.mocked(embed)).toHaveBeenCalledTimes(2)
      })
      expect(screen.getByTestId("stMetricChart")).toBeVisible()
    })

    it.each([
      {
        name: "hides the chart tooltip on touch scroll",
        chartData: [1, 2, 3],
        isTooltipVisible: false,
      },
      {
        name: "ignores touch scroll without chart data",
        chartData: [],
        isTooltipVisible: true,
      },
    ])("$name", ({ chartData, isTooltipVisible }) => {
      const tooltip = document.createElement("div")
      tooltip.id = "vg-tooltip-element"
      tooltip.classList.add("visible")
      document.body.appendChild(tooltip)

      try {
        render(<Metric {...getProps({ chartData })} />)
        // The browser fires pointercancel when a touch turns into a scroll.
        document.body.dispatchEvent(
          new Event("pointercancel", { bubbles: true })
        )

        expect(tooltip.classList.contains("visible")).toBe(isTooltipVisible)
      } finally {
        tooltip.remove()
      }
    })

    it("styles the shared tooltip from the hovered sparkline's theme", async () => {
      const user = userEvent.setup()
      const chartProps = getProps({
        chartData: [1, 2, 3],
        chartType: MetricProto.ChartType.LINE,
      })
      render(
        <>
          <ThemeProvider theme={lightTheme.emotion}>
            <Metric {...chartProps} />
          </ThemeProvider>
          <ThemeProvider theme={darkTheme.emotion}>
            <Metric {...chartProps} />
          </ThemeProvider>
        </>
      )
      const lightColor = normalizeCssColor(lightTheme.emotion.colors.bodyText)
      const darkColor = normalizeCssColor(darkTheme.emotion.colors.bodyText)
      const [lightChart, darkChart] = screen.getAllByTestId("stMetricChart")

      expect(getLastTooltipRuleTextColor()).toBe(darkColor)

      await user.hover(lightChart)
      expect(getLastTooltipRuleTextColor()).toBe(lightColor)

      await user.hover(darkChart)
      expect(getLastTooltipRuleTextColor()).toBe(darkColor)
    })

    it("passes chart data presence to useCalculatedDimensions", () => {
      const withChart = getProps({
        chartData: [1, 2, 3],
        chartType: MetricProto.ChartType.LINE,
      })
      const withoutChart = getProps({
        chartData: [],
        chartType: MetricProto.ChartType.LINE,
      })
      const { rerender } = render(<Metric {...withChart} />)

      expect(vi.mocked(useCalculatedDimensions)).toHaveBeenLastCalledWith([
        true,
      ])

      rerender(<Metric {...withoutChart} />)
      expect(vi.mocked(useCalculatedDimensions)).toHaveBeenLastCalledWith([
        false,
      ])

      rerender(<Metric {...withChart} />)
      expect(vi.mocked(useCalculatedDimensions)).toHaveBeenLastCalledWith([
        true,
      ])
    })

    it("loads vega-embed only after chart data is provided", async () => {
      const { rerender } = render(<Metric {...getProps()} />)
      expect(vi.mocked(loadVegaEmbed)).not.toHaveBeenCalled()

      rerender(
        <Metric
          {...getProps({
            chartData: [1, 2, 3],
            chartType: MetricProto.ChartType.LINE,
          })}
        />
      )

      expect(vi.mocked(loadVegaEmbed)).toHaveBeenCalledTimes(1)
      await waitFor(() => {
        expect(vi.mocked(embed)).toHaveBeenCalledTimes(1)
      })
    })

    it("does not embed a chart that unmounts while vega-embed loads", async () => {
      const { promise, resolve } =
        Promise.withResolvers<Awaited<ReturnType<typeof loadVegaEmbed>>>()
      vi.mocked(loadVegaEmbed).mockReturnValueOnce(promise)

      const { unmount } = render(
        <Metric
          {...getProps({
            chartData: [1, 2, 3],
            chartType: MetricProto.ChartType.LINE,
          })}
        />
      )
      expect(vi.mocked(loadVegaEmbed)).toHaveBeenCalledTimes(1)
      unmount()

      resolve({ embed, expressionInterpreter })
      // renderChart subscribed to this promise before this await, so its
      // cancellation check runs before the assertion.
      await promise

      expect(vi.mocked(embed)).not.toHaveBeenCalled()
    })

    it("leaves the chart empty if vega-embed fails to load", async () => {
      const loadError = new Error(
        "Failed to fetch dynamically imported module"
      )
      vi.mocked(loadVegaEmbed).mockRejectedValueOnce(loadError)
      const logDebugSpy = vi.spyOn(getLogger("Metric"), "debug")

      render(
        <Metric
          {...getProps({
            body: "42",
            chartData: [1, 2, 3],
            chartType: MetricProto.ChartType.LINE,
          })}
        />
      )

      await waitFor(() => {
        expect(logDebugSpy).toHaveBeenCalledWith(
          "Failed to embed metric chart:",
          loadError
        )
      })
      expect(screen.getByTestId("stMetricValue")).toHaveTextContent("42")
      expect(screen.getByTestId("stMetricChart")).toBeEmptyDOMElement()
      expect(vi.mocked(embed)).not.toHaveBeenCalled()
    })

    it("finalizes vega-embed if it resolves after unmount", async () => {
      const lateFinalize = vi.fn()
      const { promise, resolve } = Promise.withResolvers<{
        finalize: () => void
      }>()
      vi.mocked(embed).mockReturnValue(promise as ReturnType<typeof embed>)

      const { unmount } = render(
        <Metric
          {...getProps({
            chartData: [1, 2, 3],
            chartType: MetricProto.ChartType.LINE,
          })}
        />
      )

      await waitFor(() => {
        expect(vi.mocked(embed)).toHaveBeenCalled()
      })
      unmount()

      resolve({ finalize: lateFinalize })

      await waitFor(() => {
        expect(lateFinalize).toHaveBeenCalledTimes(1)
      })
    })

    it("does not load vega-embed when width is zero", () => {
      vi.mocked(useCalculatedDimensions).mockReturnValue({
        width: 0,
        height: 100,
        elementRef: { current: null },
      })

      const props = getProps({
        chartData: [1, 2, 3, 4, 5],
        chartType: MetricProto.ChartType.LINE,
      })

      render(<Metric {...props} />)

      expect(vi.mocked(loadVegaEmbed)).not.toHaveBeenCalled()
    })

    it("renders chart with different chart types", async () => {
      const chartTypes = [
        MetricProto.ChartType.LINE,
        MetricProto.ChartType.BAR,
        MetricProto.ChartType.AREA,
      ]

      for (const chartType of chartTypes) {
        vi.clearAllMocks()

        const props = getProps({
          chartData: [1, 2, 3, 4, 5],
          chartType,
        })

        render(<Metric {...props} />)

        await waitFor(() => {
          expect(vi.mocked(embed)).toHaveBeenCalled()
        })
      }
    })

    it("handles single value chartData by duplicating the value", async () => {
      const props = getProps({
        chartData: [42],
        chartType: MetricProto.ChartType.LINE,
      })

      render(<Metric {...props} />)

      await waitFor(() => {
        expect(vi.mocked(embed)).toHaveBeenCalledWith(
          expect.any(HTMLElement),
          expect.objectContaining({
            data: {
              values: [
                { x: 0, y: 42 },
                { x: 1, y: 42 },
              ],
            },
          }),
          expect.any(Object)
        )
      })
    })

    it("formats the tooltip correctly", async () => {
      const chartData = [10.123, 20.456, 30.789]
      const props = getProps({
        chartData,
        chartType: MetricProto.ChartType.LINE,
      })

      render(<Metric {...props} />)

      await waitFor(() => {
        expect(vi.mocked(embed)).toHaveBeenCalled()
      })

      const embedCall = vi.mocked(embed).mock.calls[0]
      const tooltipOptions = embedCall[2]?.tooltip as {
        formatTooltip: (value: { y: number }) => string
      }

      expect(tooltipOptions).toBeDefined()
      expect(tooltipOptions.formatTooltip({ y: 12.345 })).toBe("12.345")
      expect(tooltipOptions.formatTooltip({ y: 42 })).toBe("42")
    })

    it.each([
      ["line", MetricProto.ChartType.LINE],
      ["bar", MetricProto.ChartType.BAR],
      ["area", MetricProto.ChartType.AREA],
    ])(
      "patches %s sparklines so Vega logs no Infinite extent warnings",
      async (_name, chartType) => {
        render(
          <Metric {...getProps({ chartData: [1, 4, 2, 5], chartType })} />
        )
        await waitFor(() => {
          expect(vi.mocked(embed)).toHaveBeenCalled()
        })
        const [, spec, options] = vi.mocked(embed).mock.calls[0]
        const { patch } = options as { patch: (spec: VgSpec) => VgSpec }
        expect(patch).toBeInstanceOf(Function)
        const [, pointsLayer] = (
          spec as { layer: Array<{ params: [{ name: string }] }> }
        ).layer
        const hoverParam = pointsLayer.params[0].name

        const compiled = compile(spec as TopLevelSpec).spec
        const unpatchedWarnings = await countInfiniteExtentWarnings(
          compiled,
          hoverParam
        )
        // Vega-Lite warns without the patch (vega/vega-lite#6922). If this
        // fails after an upgrade, check whether the patch is still needed.
        expect(unpatchedWarnings.every(count => count > 0)).toBe(true)
        expect(
          await countInfiniteExtentWarnings(patch(compiled), hoverParam)
        ).toEqual([0, 0])
      }
    )
  })

  describe("getMetricChartSpec function", () => {
    it("generates correct spec for line chart", () => {
      const chartData = [1, 2, 3, 4, 5]
      const spec = getMetricChartSpec(
        chartData,
        MetricProto.ChartType.LINE,
        200,
        mockTheme.emotion,
        MetricProto.MetricColor.RED
      )

      expect(spec).toMatchObject({
        $schema: EXPECTED_VEGA_LITE_SCHEMA,
        width: 200,
        data: {
          values: chartData.map((value, index) => ({ x: index, y: value })),
        },
        layer: expect.arrayContaining([
          expect.objectContaining({
            mark: expect.objectContaining({
              type: "line",
              strokeCap: "round",
              strokeWidth: mockTheme.emotion.sizes.metricStrokeWidth,
            }),
          }),
        ]),
      })
    })

    it("generates correct spec for bar chart", () => {
      const chartData = [1, 2, 3, 4, 5]
      const spec = getMetricChartSpec(
        chartData,
        MetricProto.ChartType.BAR,
        200,
        mockTheme.emotion,
        MetricProto.MetricColor.GREEN
      )

      expect(spec).toMatchObject({
        layer: expect.arrayContaining([
          expect.objectContaining({
            mark: expect.objectContaining({
              type: "bar",
              cornerRadius: 9999,
            }),
          }),
        ]),
        config: expect.objectContaining({
          padding: { left: 0, right: 0, top: 2, bottom: 2 },
        }),
      })
    })

    it("generates correct spec for area chart", () => {
      const chartData = [1, 2, 3, 4, 5]
      const spec = getMetricChartSpec(
        chartData,
        MetricProto.ChartType.AREA,
        200,
        mockTheme.emotion,
        MetricProto.MetricColor.GRAY
      )

      expect(spec).toMatchObject({
        layer: expect.arrayContaining([
          expect.objectContaining({
            mark: expect.objectContaining({
              type: "area",
              opacity: 1,
              line: expect.objectContaining({
                strokeWidth: mockTheme.emotion.sizes.metricStrokeWidth,
                strokeCap: "round",
              }),
            }),
            encoding: expect.objectContaining({
              y2: { datum: 1 },
            }),
          }),
        ]),
      })
    })

    it.each([
      { chartData: [100, 110, 105], expectedBaseline: 100 },
      { chartData: [-30, -20, -25], expectedBaseline: -30 },
      { chartData: [-10, 0, 10], expectedBaseline: 0 },
      { chartData: [0, 0, 0], expectedBaseline: 0 },
      { chartData: [42], expectedBaseline: 42 },
      { chartData: [], expectedBaseline: 0 },
      // Series that only touch zero do not cross it: they still anchor to
      // the data minimum rather than diverging around the zero line.
      { chartData: [-2, -1, 0], expectedBaseline: -2 },
      { chartData: [0, 5, 10], expectedBaseline: 0 },
      // Non-finite values don't count because the chart draws them as gaps.
      { chartData: [Number.NaN, 3, 1], expectedBaseline: 1 },
      { chartData: [Number.NEGATIVE_INFINITY, 2, 3], expectedBaseline: 2 },
      { chartData: [Number.NEGATIVE_INFINITY, -1], expectedBaseline: -1 },
      { chartData: [Number.NaN, Number.NaN], expectedBaseline: 0 },
    ])(
      "sets area chart baseline to $expectedBaseline for $chartData",
      ({ chartData, expectedBaseline }) => {
        const spec = getMetricChartSpec(
          chartData,
          MetricProto.ChartType.AREA,
          200,
          mockTheme.emotion,
          MetricProto.MetricColor.GRAY
        ) as TopLevelSpec & {
          layer: Array<{ encoding?: { y2?: { datum: number } } }>
        }

        expect(spec.layer[0].encoding?.y2).toEqual({
          datum: expectedBaseline,
        })
      }
    )

    it.each([
      { chartType: MetricProto.ChartType.LINE, name: "line" },
      { chartType: MetricProto.ChartType.BAR, name: "bar" },
    ])("does not set a y2 baseline for $name charts", ({ chartType }) => {
      const spec = getMetricChartSpec(
        [-10, 0, 10],
        chartType,
        200,
        mockTheme.emotion,
        MetricProto.MetricColor.GRAY
      ) as TopLevelSpec & {
        layer: Array<{ encoding?: { y2?: { datum: number } } }>
      }

      expect(spec.layer[0].encoding?.y2).toBeUndefined()
    })

    it.each([
      [
        "line",
        MetricProto.ChartType.LINE,
        [1, 3],
        [1, "gap", "gap", "gap", 3],
      ],
      ["bar", MetricProto.ChartType.BAR, [0, 3], [1, 3]],
      [
        "area",
        MetricProto.ChartType.AREA,
        [1, 3],
        [1, "gap", "gap", "gap", 3],
      ],
    ])(
      "maps non-finite values to null and keeps a finite y domain in %s charts",
      async (_name, chartType, expectedYDomain, expectedDrawnValues) => {
        const spec = getMetricChartSpec(
          [
            1,
            Number.NaN,
            Number.POSITIVE_INFINITY,
            Number.NEGATIVE_INFINITY,
            3,
          ],
          chartType,
          200,
          mockTheme.emotion,
          MetricProto.MetricColor.GRAY
        )

        const data = spec.data as { values: { y: number | null }[] }
        expect(data.values.map(row => row.y)).toEqual([1, null, null, null, 3])
        // Metric embeds the spec with the same patch.
        const view = new View(
          parse(pruneRedundantDomainFields(compile(spec).spec)),
          { renderer: "none" }
        )
        try {
          await view.runAsync()
          expect(view.scale("y").domain()).toEqual(expectedYDomain)
          // Lines and areas break at the missing values; bars skip them.
          expect(getDrawnValues(view)).toEqual(expectedDrawnValues)
        } finally {
          view.finalize()
        }
      }
    )

    it("handles single value by duplicating it", () => {
      const chartData = [42]
      const spec = getMetricChartSpec(
        chartData,
        MetricProto.ChartType.LINE,
        200,
        mockTheme.emotion,
        MetricProto.MetricColor.RED
      )

      const data = spec.data as { values: { x: number; y: number }[] }
      expect(data?.values).toEqual([
        { x: 0, y: 42 },
        { x: 1, y: 42 },
      ])
    })

    it("sets correct width and height", () => {
      const spec = getMetricChartSpec(
        [1, 2, 3],
        MetricProto.ChartType.LINE,
        150,
        mockTheme.emotion,
        MetricProto.MetricColor.RED
      ) as TopLevelSpec & { width: number; height: number }

      expect(spec.width).toBe(150)
      expect(typeof spec.height).toBe("number")
      expect(spec.height).toBeGreaterThan(0)
    })

    it("includes interactive hover selection", () => {
      const spec = getMetricChartSpec(
        [1, 2, 3],
        MetricProto.ChartType.LINE,
        200,
        mockTheme.emotion,
        MetricProto.MetricColor.RED
      ) as TopLevelSpec & { layer: unknown[] }

      // Check for hover selection parameter
      const pointsLayer = spec.layer?.[1] as { params?: unknown[] }
      expect(pointsLayer?.params).toBeDefined()
      expect(pointsLayer?.params?.[0]).toMatchObject({
        select: expect.objectContaining({
          type: "point",
          encodings: ["x"],
          nearest: true,
          on: "mousemove",
          clear: "mouseleave",
        }),
      })
    })

    it("throttles hover selection for large datasets", () => {
      const largeChartData = Array.from({ length: 1500 }, (_, index) =>
        Number(index)
      )
      const spec = getMetricChartSpec(
        largeChartData,
        MetricProto.ChartType.LINE,
        200,
        mockTheme.emotion,
        MetricProto.MetricColor.RED
      ) as TopLevelSpec & { layer: unknown[] }

      const pointsLayer = spec.layer?.[1] as { params?: unknown[] }
      expect(pointsLayer?.params?.[0]).toMatchObject({
        select: expect.objectContaining({
          on: "mousemove{16}",
        }),
      })
    })

    it("includes highlighted points layer", () => {
      const spec = getMetricChartSpec(
        [1, 2, 3],
        MetricProto.ChartType.LINE,
        200,
        mockTheme.emotion,
        MetricProto.MetricColor.RED
      ) as TopLevelSpec & { layer: unknown[] }

      // Check for highlighted points layer
      const highlightedPointsLayer = spec.layer?.[2] as { mark?: unknown }
      expect(highlightedPointsLayer?.mark).toMatchObject({
        type: "point",
        filled: true,
        size: 65,
        tooltip: true,
      })
    })
  })

  describe("Delta description", () => {
    it("renders delta description when provided with delta", () => {
      const props = getProps({
        delta: "-5%",
        deltaDescription: "month over month",
      })
      render(<Metric {...props} />)

      expect(screen.getByTestId("stMetricDeltaDescription")).toHaveTextContent(
        "month over month"
      )
      expect(screen.getByTestId("stMetricDelta")).toBeVisible()
    })

    it("renders delta description without delta value", () => {
      const props = getProps({
        delta: "",
        deltaDescription: "since yesterday",
      })
      render(<Metric {...props} />)

      expect(screen.getByTestId("stMetricDeltaDescription")).toHaveTextContent(
        "since yesterday"
      )
      expect(screen.queryByTestId("stMetricDelta")).not.toBeInTheDocument()
    })

    it("does not render delta description when not provided", () => {
      const props = getProps({ delta: "-5%" })
      render(<Metric {...props} />)

      expect(
        screen.queryByTestId("stMetricDeltaDescription")
      ).not.toBeInTheDocument()
    })

    it("renders delta description with correct styling and title attribute", () => {
      const description = "compared to previous month average"
      const props = getProps({
        delta: "+10%",
        deltaDescription: description,
      })
      render(<Metric {...props} />)

      const descriptionElement = screen.getByTestId("stMetricDeltaDescription")
      // Font size and opacity are handled by the inner StreamlitMarkdown with isLabel + isCaption
      // StyledDeltaDescription provides flex truncation properties
      expect(descriptionElement).toHaveStyle({
        overflow: "hidden",
      })
      expect(descriptionElement).toHaveAttribute("title", description)
    })

    it("connects delta to description via aria-describedby", () => {
      const props = getProps({
        delta: "-5%",
        deltaDescription: "month over month",
      })
      render(<Metric {...props} />)

      const descriptionElement = screen.getByTestId("stMetricDeltaDescription")
      const deltaElement = screen.getByTestId("stMetricDelta")

      expect(descriptionElement.id).toBeTruthy()
      expect(deltaElement).toHaveAttribute(
        "aria-describedby",
        descriptionElement.id
      )
    })
  })

  describe("Icon", () => {
    it("renders icon when provided", () => {
      render(<Metric {...getProps({ icon: ":material/thermostat:" })} />)
      expect(screen.getByTestId("stMetricIcon")).toBeVisible()
    })

    it("does not render icon when not provided", () => {
      render(<Metric {...getProps()} />)
      expect(screen.queryByTestId("stMetricIcon")).not.toBeInTheDocument()
    })

    it("does not render icon when icon is empty string", () => {
      render(<Metric {...getProps({ icon: "" })} />)
      expect(screen.queryByTestId("stMetricIcon")).not.toBeInTheDocument()
    })
  })
})
