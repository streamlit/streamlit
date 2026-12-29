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

import { type ReactElement, useContext } from "react"

import { screen, within } from "@testing-library/react"
import { getContrast, lighten } from "color2k"

import {
  Block as BlockProto,
  CustomThemeConfig,
  type ThemeOverride,
} from "@streamlit/protobuf"

import {
  FlexContext,
  type IFlexContext,
} from "~lib/components/core/Layout/FlexContext"
import ThemeProvider from "~lib/components/core/ThemeProvider"
import { DefaultButtonSizeContext } from "~lib/components/shared/BaseButton/DefaultButtonSizeContext"
import { ToolbarBesideBoundaryContext } from "~lib/components/shared/Toolbar/BesideToolbar"
import { ToolbarBesideContext } from "~lib/components/shared/Toolbar/Toolbar"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import { mockTheme } from "~lib/mocks/mockTheme"
import {
  mockEllipsizedLabels,
  render,
  renderWithContexts,
} from "~lib/test_util"
import { darkTheme, lightTheme } from "~lib/theme/themeConfigs"
import type { EmotionThemeColors } from "~lib/theme/types"

import Card, { type CardProps } from "./Card"

const getProps = (
  elementProps: Partial<BlockProto.Card> = {},
  props: Partial<CardProps> = {}
): CardProps => ({
  element: BlockProto.Card.create({
    label: "Revenue",
    border: true,
    elevated: false,
    ...elementProps,
  }),
  hasFixedHeight: false,
  hasStretchHeight: true,
  hasContentWidth: false,
  hasFixedWidth: false,
  isStale: false,
  headerExtras: null,
  body: <div>body</div>,
  ...props,
})

/** jsdom drops the space between the layers of a multi-layer shadow. */
const normalizeShadow = (shadow: string): string =>
  shadow.replaceAll(/,\s*/g, ",")

describe("Card", () => {
  it("is a group named by its label and described by its caption", () => {
    render(<Card {...getProps({ caption: "Last 12 months" })} />)

    const card = screen.getByRole("group", { name: "Revenue" })
    expect(card).toBe(screen.getByTestId("stCard"))
    expect(card).toHaveAccessibleDescription("Last 12 months")
    expect(card).toHaveClass("stCard")
  })

  it("names the group from the rendered label text, not its Markdown", () => {
    render(<Card {...getProps({ label: "**Bold** :red[label]" })} />)

    expect(screen.getByRole("group")).toHaveAccessibleName("Bold label")
  })

  it("has no description and no caption element without a caption", () => {
    render(<Card {...getProps()} />)

    expect(screen.getByTestId("stCard")).not.toHaveAttribute(
      "aria-describedby"
    )
    expect(screen.queryByTestId("stCardCaption")).not.toBeInTheDocument()
  })

  it("mutes the caption box so a clipped caption's ellipsis is muted too", () => {
    render(<Card {...getProps({ caption: "Last 12 months" })} />)

    expect(screen.getByTestId("stCardCaption")).toHaveStyle({
      opacity: String(mockTheme.emotion.opacities.secondary),
    })
  })

  it("is not a heading and is not focusable", () => {
    render(<Card {...getProps()} />)

    expect(screen.queryByRole("heading")).not.toBeInTheDocument()
    expect(screen.getByTestId("stCard")).not.toHaveAttribute("tabindex")
  })

  it("renders a help icon only when help is set", () => {
    const { unmount } = render(<Card {...getProps()} />)
    expect(
      screen.queryByRole("button", { name: /help/i })
    ).not.toBeInTheDocument()
    unmount()

    render(<Card {...getProps({ help: "More details" })} />)
    expect(screen.getByRole("button", { name: /help/i })).toBeVisible()
  })

  it("keeps a base-size help trigger with a smaller glyph", () => {
    render(<Card {...getProps({ help: "More details" })} />)

    const { base, md } = mockTheme.emotion.iconSizes
    const help = screen.getByRole("button", { name: /help/i })
    expect(help).toHaveStyle({ width: base, height: base })
    const glyph = help.querySelector("svg.icon")
    expect(glyph).toHaveStyle({ width: md, height: md })
  })

  it("hides the icon from assistive technology", () => {
    render(<Card {...getProps({ icon: ":material/payments:" })} />)

    const icon = screen
      .getByTestId("stCardHeader")
      .querySelector("[aria-hidden]")
    expect(icon).toHaveAttribute("aria-hidden", "true")
    expect(icon).toContainElement(screen.getByTestId("stIconMaterial"))
    expect(screen.getByRole("group")).toHaveAccessibleName("Revenue")
  })

  describe("slots", () => {
    it("renders the header extras and body", () => {
      render(
        <Card
          {...getProps(
            {},
            { headerExtras: <button type="button">act</button> }
          )}
        />
      )

      expect(
        within(screen.getByTestId("stCardHeaderExtras")).getByRole("button", {
          name: "act",
        })
      ).toBeVisible()
      expect(screen.getByText("body")).toBeVisible()
    })

    it("renders no wrapper for an empty header extras slot", () => {
      render(<Card {...getProps()} />)

      expect(
        screen.queryByTestId("stCardHeaderExtras")
      ).not.toBeInTheDocument()
      expect(screen.getByTestId("stCardHeader")).toBeVisible()
    })

    it("defaults button size to small in the header extras only", () => {
      const SizeProbe = ({ name }: { name: string }): ReactElement => (
        <span data-testid={name}>
          {useContext(DefaultButtonSizeContext) ?? "unset"}
        </span>
      )
      render(
        <Card
          {...getProps(
            {},
            {
              headerExtras: <SizeProbe name="extras-size" />,
              body: <SizeProbe name="body-size" />,
            }
          )}
        />
      )

      expect(screen.getByTestId("extras-size")).toHaveTextContent("small")
      expect(screen.getByTestId("body-size")).toHaveTextContent("unset")
    })

    it("clears an inherited compact default in the body", () => {
      const SizeProbe = ({ name }: { name: string }): ReactElement => (
        <span data-testid={name}>
          {useContext(DefaultButtonSizeContext) ?? "unset"}
        </span>
      )
      // Nested card under another card's header_extras (or any compact parent).
      render(
        <DefaultButtonSizeContext.Provider value="small">
          <Card
            {...getProps(
              {},
              {
                headerExtras: <SizeProbe name="nested-extras-size" />,
                body: <SizeProbe name="nested-body-size" />,
              }
            )}
          />
        </DefaultButtonSizeContext.Provider>
      )

      expect(screen.getByTestId("nested-extras-size")).toHaveTextContent(
        "small"
      )
      expect(screen.getByTestId("nested-body-size")).toHaveTextContent("unset")
    })
  })

  describe("surface", () => {
    it.each([
      ["outlined", true, false],
      ["outlined and elevated", true, true],
      ["elevated without outline", false, true],
    ])("rounds the corners of a %s card", (_name, border, elevated) => {
      render(<Card {...getProps({ border, elevated })} />)

      expect(screen.getByTestId("stCard")).toHaveStyle({
        borderRadius: mockTheme.emotion.radii.default,
      })
    })

    it("draws the outline in the border color only with a border", () => {
      const { unmount } = render(
        <Card {...getProps({ border: true, elevated: false })} />
      )
      expect(screen.getByTestId("stCard")).toHaveStyle({
        borderColor: mockTheme.emotion.colors.borderColor,
      })
      unmount()

      render(<Card {...getProps({ border: false, elevated: true })} />)
      expect(screen.getByTestId("stCard")).toHaveStyle({
        borderColor: "transparent",
      })
    })

    it("has no frame or padding without border and elevation", () => {
      render(<Card {...getProps({ border: false, elevated: false })} />)

      const card = screen.getByTestId("stCard")
      expect(card).not.toHaveStyle({
        borderRadius: mockTheme.emotion.radii.default,
      })
      expect(getComputedStyle(card).padding).toBe("")
      expect(getComputedStyle(card).borderStyle).toBe("")
      expect(getComputedStyle(card).boxShadow).toBe("")
    })

    it("has no shadow or fill unless elevated", () => {
      render(<Card {...getProps({ border: true, elevated: false })} />)

      const card = screen.getByTestId("stCard")
      expect(getComputedStyle(card).boxShadow).toBe("")
      expect(card).not.toHaveStyle({
        backgroundColor: mockTheme.emotion.colors.bgColor,
      })
    })

    it("draws the card shadow and the theme background when elevated in a light theme", () => {
      render(<Card {...getProps({ elevated: true })} />)

      const card = screen.getByTestId("stCard")
      expect(normalizeShadow(getComputedStyle(card).boxShadow)).toBe(
        normalizeShadow(mockTheme.emotion.shadows.card)
      )
      expect(card).toHaveStyle({
        backgroundColor: mockTheme.emotion.colors.bgColor,
      })
    })

    it("lightens the background when elevated in a dark theme", () => {
      render(
        <ThemeProvider theme={darkTheme.emotion}>
          <Card {...getProps({ elevated: true })} />
        </ThemeProvider>
      )

      const card = screen.getByTestId("stCard")
      expect(normalizeShadow(getComputedStyle(card).boxShadow)).toBe(
        normalizeShadow(darkTheme.emotion.shadows.card)
      )
      expect(card).toHaveStyle({
        backgroundColor: lighten(darkTheme.emotion.colors.bgColor, 0.05),
      })
      expect(card).not.toHaveStyle({
        backgroundColor: darkTheme.emotion.colors.bgColor,
      })
    })

    describe("contents theme", () => {
      const surfaces = (colors: EmotionThemeColors): string =>
        [
          colors.bgColor,
          colors.secondaryBg,
          colors.codeBackgroundColor,
          colors.dataframeHeaderBackgroundColor,
          colors.bgMix,
        ].join("|")
      const ThemeProbe = ({ id = "probe" }: { id?: string }): ReactElement => (
        <div data-testid={id}>{surfaces(useEmotionTheme().colors)}</div>
      )

      it("keeps the theme for the contents of an elevated card in a light theme", () => {
        render(
          <Card {...getProps({ elevated: true }, { body: <ThemeProbe /> })} />
        )

        expect(screen.getByTestId("probe")).toHaveTextContent(
          surfaces(mockTheme.emotion.colors)
        )
      })

      it("keeps the theme for the contents of a flat card in a dark theme", () => {
        render(
          <ThemeProvider theme={darkTheme.emotion}>
            <Card {...getProps({}, { body: <ThemeProbe /> })} />
          </ThemeProvider>
        )

        expect(screen.getByTestId("probe")).toHaveTextContent(
          surfaces(darkTheme.emotion.colors)
        )
      })

      it("lightens the background and recesses input fills in an elevated dark card", () => {
        const dark = darkTheme.emotion.colors
        render(
          <ThemeProvider theme={darkTheme.emotion}>
            <Card
              {...getProps({ elevated: true }, { body: <ThemeProbe /> })}
            />
          </ThemeProvider>
        )

        const [bgColor, secondaryBg, code, dataframeHeader, bgMix] = screen
          .getByTestId("probe")
          .textContent.split("|")
        expect(bgColor).toBe(lighten(dark.bgColor, 0.05))
        expect(secondaryBg).toBe(dark.bgColor)
        // Derived colors follow the updated surfaces.
        expect(bgMix).not.toBe(dark.bgMix)
        // The stock main-area code fill is lighter than the page, so it takes
        // the page background to stay visible against the card. Syntax
        // comments (gray70) have 4.87:1 contrast on it, up from 4.23:1.
        expect(code).toBe(dark.bgColor)
        expect(dataframeHeader).toBe(dark.dataframeHeaderBackgroundColor)
      })

      it("keeps the sidebar code background in an elevated dark card", () => {
        const sidebarCode = "#1A1917"
        const sidebar = {
          ...darkTheme.emotion,
          colors: {
            ...darkTheme.emotion.colors,
            bgColor: "#21201D",
            codeBackgroundColor: sidebarCode,
          },
        }
        render(
          <ThemeProvider theme={sidebar}>
            <Card
              {...getProps({ elevated: true }, { body: <ThemeProbe /> })}
            />
          </ThemeProvider>
        )

        const code = screen.getByTestId("probe").textContent.split("|")[2]
        // The sidebar code fill is already darker than the sidebar, so it
        // stays: comments (gray70) have 4.7:1 contrast on it but only 4.4:1
        // on the sidebar background.
        expect(code).toBe(sidebarCode)
      })

      it.each([
        ["main area", darkTheme.emotion.colors.bgColor],
        ["sidebar", "#21201D"],
      ])(
        "keeps 3:1 contrast between the focus border and input fills in the %s",
        (_name, bgColor) => {
          const surroundings = {
            ...darkTheme.emotion,
            colors: { ...darkTheme.emotion.colors, bgColor },
          }
          render(
            <ThemeProvider theme={surroundings}>
              <Card
                {...getProps({ elevated: true }, { body: <ThemeProbe /> })}
              />
            </ThemeProvider>
          )

          const inputFill = screen
            .getByTestId("probe")
            .textContent.split("|")[1]
          expect(
            getContrast(darkTheme.emotion.colors.primary, inputFill)
          ).toBeGreaterThanOrEqual(3)
        }
      )

      it("keeps a light code background when the surrounding one would hide the code text", () => {
        const surroundings = {
          ...darkTheme.emotion,
          colors: {
            ...darkTheme.emotion.colors,
            codeBackgroundColor: "#F4F4F4",
            codeTextColor: "#171614",
          },
        }
        render(
          <ThemeProvider theme={surroundings}>
            <Card
              {...getProps({ elevated: true }, { body: <ThemeProbe /> })}
            />
          </ThemeProvider>
        )

        expect(screen.getByTestId("probe").textContent.split("|")[2]).toBe(
          "#F4F4F4"
        )
      })

      it("lightens the background of the surrounding theme context", () => {
        const surroundings = {
          ...darkTheme.emotion,
          colors: { ...darkTheme.emotion.colors, bgColor: "#102030" },
        }
        render(
          <ThemeProvider theme={surroundings}>
            <Card
              {...getProps({ elevated: true }, { body: <ThemeProbe /> })}
            />
          </ThemeProvider>
        )

        expect(screen.getByTestId("stCard")).toHaveStyle({
          backgroundColor: lighten("#102030", 0.05),
        })
        expect(screen.getByTestId("probe").textContent.split("|")[0]).toBe(
          lighten("#102030", 0.05)
        )
      })

      it("keeps the surrounding background in a custom light theme", () => {
        const surroundings = {
          ...mockTheme.emotion,
          colors: { ...mockTheme.emotion.colors, bgColor: "#f0f4ff" },
        }
        render(
          <ThemeProvider theme={surroundings}>
            <Card
              {...getProps({ elevated: true }, { body: <ThemeProbe /> })}
            />
          </ThemeProvider>
        )

        expect(screen.getByTestId("stCard")).toHaveStyle({
          backgroundColor: "#f0f4ff",
        })
        expect(screen.getByTestId("probe").textContent.split("|")[0]).toBe(
          "#f0f4ff"
        )
      })

      it("lightens again for a nested elevated card in a dark theme", () => {
        const dark = darkTheme.emotion.colors
        render(
          <ThemeProvider theme={darkTheme.emotion}>
            <Card
              {...getProps(
                { elevated: true },
                {
                  body: (
                    <Card
                      {...getProps(
                        { label: "Inner", elevated: true },
                        { body: <ThemeProbe id="inner" /> }
                      )}
                    />
                  ),
                }
              )}
            />
          </ThemeProvider>
        )

        const [inner] = screen.getAllByTestId("stCard").slice(1)
        expect(inner).toHaveStyle({
          backgroundColor: lighten(lighten(dark.bgColor, 0.05), 0.05),
        })
        expect(screen.getByTestId("inner").textContent.split("|")[0]).toBe(
          lighten(lighten(dark.bgColor, 0.05), 0.05)
        )
      })
    })

    it("sets the width context for its contents", () => {
      const ContextProbe = (): React.ReactElement => {
        const context = useContext(FlexContext)
        return (
          <div data-testid="probe">
            {String(context?.parentWidth)}|
            {String(context?.isInContentWidthContainer)}
          </div>
        )
      }
      const outer = {
        parentWidth: undefined,
        isInContentWidthContainer: true,
      } as IFlexContext

      const { unmount } = render(
        <FlexContext.Provider value={outer}>
          <Card
            {...getProps(
              {},
              { hasFixedWidth: true, parentWidth: 150, body: <ContextProbe /> }
            )}
          />
        </FlexContext.Provider>
      )
      // A fixed-width card overrides a content-width ancestor.
      expect(screen.getByTestId("probe")).toHaveTextContent("150|false")
      unmount()

      render(
        <Card
          {...getProps({}, { hasContentWidth: true, body: <ContextProbe /> })}
        />
      )
      expect(screen.getByTestId("probe")).toHaveTextContent("undefined|true")
    })
  })

  describe("element toolbars", () => {
    const BesideProbe = (): React.ReactElement => {
      const beside = useContext(ToolbarBesideContext)
      return <div data-testid="probe">{String(beside)}</div>
    }

    it("enables ToolbarBesideContext for the body", () => {
      render(<Card {...getProps({}, { body: <BesideProbe /> })} />)

      expect(screen.getByTestId("probe")).toHaveTextContent("true")
    })

    it("enables beside toolbars for a fixed-height card", () => {
      render(
        <Card
          {...getProps({}, { hasFixedHeight: true, body: <BesideProbe /> })}
        />
      )

      expect(screen.getByTestId("probe")).toHaveTextContent("true")
      // Beside bars need no reserved gutter; the card gap separates header and body.
      const scrollBody = screen.getByTestId("stCardScrollBody")
      expect(getComputedStyle(scrollBody).paddingTop).not.toMatch(/calc/)
      expect(getComputedStyle(scrollBody).marginTop).not.toMatch(/calc/)
    })

    describe("clipping boundary", () => {
      const BoundaryProbe = (): React.ReactElement => {
        const boundary = useContext(ToolbarBesideBoundaryContext)
        return (
          <div data-testid="probe">
            {boundary instanceof HTMLElement
              ? boundary.getAttribute("data-testid")
              : "none"}
          </div>
        )
      }

      it("is the scroll body for a fixed-height card", () => {
        render(
          <Card
            {...getProps(
              {},
              { hasFixedHeight: true, body: <BoundaryProbe /> }
            )}
          />
        )

        expect(screen.getByTestId("probe")).toHaveTextContent(
          "stCardScrollBody"
        )
      })

      it("does not set a clipping boundary for a card without an integer height", () => {
        render(<Card {...getProps({}, { body: <BoundaryProbe /> })} />)

        expect(screen.getByTestId("probe")).toHaveTextContent("none")
      })

      it("keeps an outer card's boundary for a nested card without an integer height", () => {
        const nested = <Card {...getProps({}, { body: <BoundaryProbe /> })} />
        render(
          <Card {...getProps({}, { hasFixedHeight: true, body: nested })} />
        )

        expect(screen.getByTestId("probe")).toHaveTextContent(
          "stCardScrollBody"
        )
      })
    })
  })

  describe("height", () => {
    it("scrolls only the body for an integer height", () => {
      render(<Card {...getProps({}, { hasFixedHeight: true })} />)

      const scrollBody = screen.getByTestId("stCardScrollBody")
      expect(scrollBody).toContainElement(screen.getByText("body"))
      expect(scrollBody).not.toContainElement(
        screen.getByTestId("stCardHeader")
      )
      expect(scrollBody).toHaveStyle("overflow-y: auto")
    })

    it("has no scroll wrapper without an integer height", () => {
      render(<Card {...getProps({}, { hasStretchHeight: true })} />)

      expect(screen.queryByTestId("stCardScrollBody")).not.toBeInTheDocument()
    })

    it.each([
      ["stretches", true, "true"],
      ["has content height", false, "false"],
    ])(
      "gives its contents a definite height only when the card %s",
      (_name, hasStretchHeight, expected) => {
        const ContextProbe = (): React.ReactElement => {
          const context = useContext(FlexContext)
          return (
            <div data-testid="probe">{String(context?.hasDefiniteHeight)}</div>
          )
        }
        const definiteParent = { hasDefiniteHeight: true } as IFlexContext

        render(
          <FlexContext.Provider value={definiteParent}>
            <Card
              {...getProps({}, { hasStretchHeight, body: <ContextProbe /> })}
            />
          </FlexContext.Provider>
        )

        expect(screen.getByTestId("probe")).toHaveTextContent(expected)
      }
    )
  })

  describe("truncation", () => {
    mockEllipsizedLabels(200, 100)

    it("shows the full label as a title when it is clipped", () => {
      render(<Card {...getProps({ label: "A **long** label" })} />)

      expect(screen.getByTestId("stCardLabel")).toHaveAttribute(
        "title",
        "A long label"
      )
    })
  })

  it("fades the border of a stale card", () => {
    render(<Card {...getProps({}, { isStale: true })} />)

    expect(screen.getByTestId("stCard")).toHaveStyle({
      borderColor: mockTheme.emotion.colors.borderColorLight,
    })
  })

  it("keeps an elevated card without an outline borderless when stale", () => {
    render(
      <Card
        {...getProps({ border: false, elevated: true }, { isStale: true })}
      />
    )

    expect(screen.getByTestId("stCard")).toHaveStyle({
      borderColor: "transparent",
    })
  })

  describe("theme override", () => {
    const themeContext = {
      activeTheme: lightTheme,
      availableThemes: [lightTheme, darkTheme],
    }
    const PrimaryProbe = (): ReactElement => (
      <div data-testid="primary">{useEmotionTheme().colors.primary}</div>
    )
    const renderScoped = (
      themeOverride: ThemeOverride.$Properties,
      elementProps: Partial<BlockProto.Card> = {},
      parentTheme = lightTheme.emotion
    ): void => {
      renderWithContexts(
        <ThemeProvider theme={parentTheme}>
          <Card
            {...getProps(elementProps, {
              themeOverride,
              body: <PrimaryProbe />,
            })}
          />
        </ThemeProvider>,
        { themeContext }
      )
    }

    it("gives the card's contents the scoped theme", () => {
      renderScoped({ values: { primaryColor: "#15803d" } })

      expect(screen.getByTestId("primary")).toHaveTextContent("#15803d")
    })

    it("paints no surface for a scope that sets no surface color", () => {
      renderScoped({ values: { primaryColor: "#15803d" } }, { border: true })

      const card = screen.getByTestId("stCard")
      expect(card).not.toHaveStyle({
        backgroundColor: lightTheme.emotion.colors.bgColor,
      })
      expect(getComputedStyle(card).color).toBe("")
    })

    it("leaves a card with an empty override unchanged", () => {
      renderScoped({}, { elevated: true })

      expect(screen.getByTestId("primary")).toHaveTextContent(
        lightTheme.emotion.colors.primary
      )
      expect(screen.getByTestId("stCard")).toHaveStyle({
        backgroundColor: lightTheme.emotion.colors.bgColor,
      })
    })

    it("paints the background color the scope sets on an outlined card", () => {
      renderScoped(
        { values: { backgroundColor: "#fff7e6", textColor: "#3b2f1e" } },
        { border: true, elevated: false }
      )

      expect(screen.getByTestId("stCard")).toHaveStyle({
        backgroundColor: "#fff7e6",
        color: "#3b2f1e",
      })
    })

    it("insets a scoped background on a card without border and elevation", () => {
      renderScoped(
        { values: { backgroundColor: "#fff7e6" } },
        { border: false, elevated: false }
      )

      const card = screen.getByTestId("stCard")
      expect(card).toHaveStyle({
        backgroundColor: "#fff7e6",
        borderRadius: lightTheme.emotion.radii.default,
      })
      expect(getComputedStyle(card).padding).not.toBe("")
    })

    it("adds no padding to a borderless card whose theme sets no background", () => {
      renderScoped(
        { values: { primaryColor: "#15803d" } },
        { border: false, elevated: false }
      )

      expect(getComputedStyle(screen.getByTestId("stCard")).padding).toBe("")
    })

    it("paints the preset background for an explicit base", () => {
      renderScoped(
        { base: CustomThemeConfig.BaseTheme.DARK },
        { border: true, elevated: false }
      )

      expect(screen.getByTestId("stCard")).toHaveStyle({
        backgroundColor: darkTheme.emotion.colors.bgColor,
        color: darkTheme.emotion.colors.bodyText,
      })
    })

    it("paints an explicit background color on an elevated dark card as it is", () => {
      renderScoped(
        { values: { backgroundColor: "#1a1a2e" } },
        { elevated: true },
        darkTheme.emotion
      )

      const card = screen.getByTestId("stCard")
      expect(card).toHaveStyle({ backgroundColor: "#1a1a2e" })
      expect(normalizeShadow(getComputedStyle(card).boxShadow)).not.toBe("")
    })

    it("still lightens an elevated dark card that sets no background color", () => {
      renderScoped(
        { values: { primaryColor: "#15803d" } },
        { elevated: true },
        darkTheme.emotion
      )

      expect(screen.getByTestId("stCard")).toHaveStyle({
        backgroundColor: lighten(darkTheme.emotion.colors.bgColor, 0.05),
      })
    })

    it("lightens the base theme's background for an elevated card with an explicit base", () => {
      renderScoped(
        { base: CustomThemeConfig.BaseTheme.DARK },
        { elevated: true },
        darkTheme.emotion
      )

      expect(screen.getByTestId("stCard")).toHaveStyle({
        backgroundColor: lighten(darkTheme.emotion.colors.bgColor, 0.05),
      })
    })

    describe("elevated dark card fills", () => {
      const FillsProbe = (): ReactElement => {
        const { colors } = useEmotionTheme()
        return (
          <>
            <div data-testid="secondary">{colors.secondaryBg}</div>
            <div data-testid="code">{colors.codeBackgroundColor}</div>
          </>
        )
      }
      const renderElevatedDark = (
        themeOverride: ThemeOverride.$Properties
      ): void => {
        renderWithContexts(
          <ThemeProvider theme={darkTheme.emotion}>
            <Card
              {...getProps(
                { elevated: true },
                { themeOverride, body: <FillsProbe /> }
              )}
            />
          </ThemeProvider>,
          { themeContext }
        )
      }

      it("keeps the secondary and code backgrounds the scope sets while lightening the card", () => {
        renderElevatedDark({
          values: {
            secondaryBackgroundColor: "#4a1d6b",
            codeBackgroundColor: "#6b3a1d",
          },
        })

        expect(screen.getByTestId("stCard")).toHaveStyle({
          backgroundColor: lighten(darkTheme.emotion.colors.bgColor, 0.05),
        })
        expect(screen.getByTestId("secondary")).toHaveTextContent("#4a1d6b")
        expect(screen.getByTestId("code")).toHaveTextContent("#6b3a1d")
      })

      it("keeps fills set in the active dark section", () => {
        renderElevatedDark({
          values: { dark: { secondaryBackgroundColor: "#4a1d6b" } },
        })

        expect(screen.getByTestId("secondary")).toHaveTextContent("#4a1d6b")
      })

      it("recesses the secondary fill when only the code fill is set", () => {
        renderElevatedDark({ values: { codeBackgroundColor: "#6b3a1d" } })
        expect(screen.getByTestId("code")).toHaveTextContent("#6b3a1d")
        expect(screen.getByTestId("secondary")).toHaveTextContent(
          darkTheme.emotion.colors.bgColor
        )
      })

      it("recesses the secondary background when the scope doesn't set it", () => {
        renderElevatedDark({ values: { primaryColor: "#15803d" } })

        expect(screen.getByTestId("secondary")).toHaveTextContent(
          darkTheme.emotion.colors.bgColor
        )
      })
    })

    it("keeps its contents mounted when a theme is added on a rerun", () => {
      const body = <div data-testid="card-body-content">Body</div>
      const { rerenderWithContexts } = renderWithContexts(
        <Card {...getProps({}, { themeOverride: {}, body })} />,
        { themeContext }
      )
      const card = screen.getByTestId("stCard")
      const bodyNode = screen.getByTestId("card-body-content")

      rerenderWithContexts(
        <Card
          {...getProps(
            {},
            {
              themeOverride: { values: { primaryColor: "#15803d" } },
              body,
            }
          )}
        />
      )

      expect(screen.getByTestId("stCard")).toBe(card)
      expect(screen.getByTestId("card-body-content")).toBe(bodyNode)
    })
  })
})
