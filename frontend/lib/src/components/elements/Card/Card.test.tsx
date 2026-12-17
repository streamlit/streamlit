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

import { Block as BlockProto } from "@streamlit/protobuf"

import {
  FlexContext,
  type IFlexContext,
} from "~lib/components/core/Layout/FlexContext"
import { DefaultButtonSizeContext } from "~lib/components/shared/BaseButton/DefaultButtonSizeContext"
import { ToolbarBesideBoundaryContext } from "~lib/components/shared/Toolbar/BesideToolbar"
import { ToolbarBesideContext } from "~lib/components/shared/Toolbar/Toolbar"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import { mockTheme } from "~lib/mocks/mockTheme"
import { mockEllipsizedLabels, render } from "~lib/test_util"

import Card, { type CardProps } from "./Card"

const getProps = (
  elementProps: Partial<BlockProto.Card> = {},
  props: Partial<CardProps> = {}
): CardProps => ({
  element: BlockProto.Card.create({
    label: "Revenue",
    border: true,
    background: false,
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

    it("defaults button size to xsmall in the header extras only", () => {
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

      expect(screen.getByTestId("extras-size")).toHaveTextContent("xsmall")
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
        <DefaultButtonSizeContext.Provider value="xsmall">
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
        "xsmall"
      )
      expect(screen.getByTestId("nested-body-size")).toHaveTextContent("unset")
    })
  })

  describe("surface", () => {
    it.each([
      ["outlined", true, false],
      ["filled with outline", true, true],
      ["filled without outline", false, true],
    ])("draws a frame for a %s card", (_name, border, background) => {
      render(<Card {...getProps({ border, background })} />)

      expect(screen.getByTestId("stCard")).toHaveStyle({
        borderRadius: mockTheme.emotion.radii.default,
      })
    })

    it("draws the outline in the border color only with a border", () => {
      const { unmount } = render(
        <Card {...getProps({ border: true, background: false })} />
      )
      expect(screen.getByTestId("stCard")).toHaveStyle({
        borderColor: mockTheme.emotion.colors.borderColor,
      })
      unmount()

      render(<Card {...getProps({ border: false, background: true })} />)
      expect(screen.getByTestId("stCard")).toHaveStyle({
        borderColor: "transparent",
      })
    })

    it("has no frame or padding without border and background", () => {
      render(<Card {...getProps({ border: false, background: false })} />)

      const card = screen.getByTestId("stCard")
      expect(card).not.toHaveStyle({
        borderRadius: mockTheme.emotion.radii.default,
      })
      expect(getComputedStyle(card).padding).toBe("")
      expect(getComputedStyle(card).borderStyle).toBe("")
    })

    it("paints the secondary background and swaps it for the contents", () => {
      const ThemeProbe = (): React.ReactElement => {
        const theme = useEmotionTheme()
        return (
          <div data-testid="probe">
            {theme.colors.bgColor}|{theme.colors.secondaryBg}|
            {theme.colors.dataframeHeaderBackgroundColor}|
            {theme.colors.codeBackgroundColor}
          </div>
        )
      }
      const { bgColor, secondaryBg } = mockTheme.emotion.colors

      render(
        <Card {...getProps({ background: true }, { body: <ThemeProbe /> })} />
      )

      expect(screen.getByTestId("stCard")).toHaveStyle({
        backgroundColor: secondaryBg,
      })
      // The table header and code backgrounds take the swapped secondary
      // background, so they differ from the card fill.
      expect(screen.getByTestId("probe")).toHaveTextContent(
        `${secondaryBg}|${bgColor}|${bgColor}|${bgColor}`
      )
    })

    it("swaps the backgrounds back for a nested filled card", () => {
      const ThemeProbe = (): React.ReactElement => {
        const theme = useEmotionTheme()
        return (
          <div data-testid="probe">
            {theme.colors.bgColor}|{theme.colors.secondaryBg}
          </div>
        )
      }
      const { bgColor, secondaryBg } = mockTheme.emotion.colors
      const inner = (
        <Card {...getProps({ background: true }, { body: <ThemeProbe /> })} />
      )

      render(<Card {...getProps({ background: true }, { body: inner })} />)

      expect(screen.getByTestId("probe")).toHaveTextContent(
        `${bgColor}|${secondaryBg}`
      )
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

    it("keeps the theme for the contents without a background", () => {
      const ThemeProbe = (): React.ReactElement => {
        const theme = useEmotionTheme()
        return <div data-testid="probe">{theme.colors.bgColor}</div>
      }

      render(<Card {...getProps({}, { body: <ThemeProbe /> })} />)

      expect(screen.getByTestId("probe")).toHaveTextContent(
        mockTheme.emotion.colors.bgColor
      )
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

  it("keeps a filled card without an outline borderless when stale", () => {
    render(
      <Card
        {...getProps({ border: false, background: true }, { isStale: true })}
      />
    )

    expect(screen.getByTestId("stCard")).toHaveStyle({
      borderColor: "transparent",
    })
  })
})
