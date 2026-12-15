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

import { screen } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"
import { darken, getContrast } from "color2k"

import { mockTheme } from "~lib/mocks/mockTheme"
import { render } from "~lib/test_util"
import { darkTheme, lightTheme } from "~lib/theme/themeConfigs"

import BaseButton, {
  BaseButtonKind,
  type BaseButtonProps,
  BaseButtonSize,
} from "./BaseButton"
import { getTertiaryActiveColor } from "./styled-components"

const getProps = (
  propOverrides: Partial<BaseButtonProps> = {}
): BaseButtonProps => ({
  kind: BaseButtonKind.SECONDARY,
  size: BaseButtonSize.MEDIUM,
  onClick: () => {},
  disabled: false,
  containerWidth: false,
  children: null,
  ...propOverrides,
})

describe("Button element", () => {
  Object.keys(BaseButtonKind).forEach(key => {
    const kind: BaseButtonKind =
      BaseButtonKind[key as keyof typeof BaseButtonKind]

    it(`renders ${kind} buttons correctly`, () => {
      render(<BaseButton {...getProps({ kind })}>Hello</BaseButton>)

      const buttonWidget = screen.getByTestId(`stBaseButton-${kind}`)

      expect(buttonWidget).toBeInTheDocument()
    })

    it(`renders disabled ${kind} correctly`, () => {
      render(
        <BaseButton {...getProps({ kind, disabled: true })}>Hello</BaseButton>
      )

      const buttonWidget = screen.getByTestId(`stBaseButton-${kind}`)
      expect(buttonWidget).toBeDisabled()
    })
  })

  Object.keys(BaseButtonSize).forEach(key => {
    const size: BaseButtonSize =
      BaseButtonSize[key as keyof typeof BaseButtonSize]

    it(`renders ${size} buttons correctly`, () => {
      render(<BaseButton {...getProps({ size })}>Hello</BaseButton>)

      const { spacing } = lightTheme.emotion
      const expectedPadding = {
        [BaseButtonSize.XSMALL]: `${spacing.twoXS} ${spacing.sm}`,
        [BaseButtonSize.SMALL]: `${spacing.twoXS} ${spacing.md}`,
        [BaseButtonSize.LARGE]: `${spacing.md} ${spacing.md}`,
        [BaseButtonSize.MEDIUM]: `${spacing.xs} ${spacing.md}`,
      }

      const buttonWidget = screen.getByRole("button")
      expect(buttonWidget).toHaveStyle(`padding: ${expectedPadding[size]}`)
    })
  })

  describe("controlSize", () => {
    const expectedMinHeights = {
      xsmall: lightTheme.emotion.sizes.buttonHeightXSmall,
      small: lightTheme.emotion.sizes.buttonHeightSmall,
      medium: lightTheme.emotion.sizes.buttonHeightMedium,
      large: lightTheme.emotion.sizes.minElementHeight,
    } as const

    it.each(Object.keys(expectedMinHeights))(
      "applies the %s min-height",
      controlSize => {
        render(
          <BaseButton
            {...getProps({
              controlSize: controlSize as keyof typeof expectedMinHeights,
            })}
          >
            Hello
          </BaseButton>
        )

        expect(screen.getByRole("button")).toHaveStyle(
          `min-height: ${expectedMinHeights[controlSize as keyof typeof expectedMinHeights]}`
        )
      }
    )

    it("matches the public rem height for each control size", () => {
      expect(expectedMinHeights).toEqual({
        xsmall: "1.5rem",
        small: "1.75rem",
        medium: "2rem",
        large: "2.5rem",
      })
    })

    it("keeps the BaseButtonSize padding when controlSize is large", () => {
      const { spacing } = lightTheme.emotion
      render(
        <BaseButton
          {...getProps({
            size: BaseButtonSize.XSMALL,
            controlSize: "large",
          })}
        >
          Hello
        </BaseButton>
      )

      expect(screen.getByRole("button")).toHaveStyle(
        `padding: ${spacing.twoXS} ${spacing.sm}`
      )
    })

    it.each(["xsmall", "small"] as const)(
      "removes vertical padding for %s",
      controlSize => {
        const { spacing } = lightTheme.emotion
        render(
          <BaseButton
            {...getProps({
              size: BaseButtonSize.SMALL,
              controlSize,
            })}
          >
            Hello
          </BaseButton>
        )

        const button = screen.getByRole("button")
        expect(button).toHaveStyle(`padding-block: ${spacing.none}`)
        expect(button).toHaveStyle(`padding-inline: ${spacing.sm}`)
      }
    )

    it.each(["xsmall", "small"] as const)(
      "uses block-level flex for %s to avoid extra wrapper height",
      controlSize => {
        render(<BaseButton {...getProps({ controlSize })}>Hello</BaseButton>)

        const button = screen.getByRole("button")
        expect(button).toHaveStyle("display: flex")
        expect(button).toHaveStyle("width: fit-content")
      }
    )

    it.each(["xsmall", "small"] as const)(
      "keeps the full container width for %s",
      controlSize => {
        render(
          <BaseButton {...getProps({ controlSize, containerWidth: true })}>
            Hello
          </BaseButton>
        )

        expect(screen.getByRole("button")).toHaveStyle("width: 100%")
      }
    )

    it.each(["medium", "large"] as const)(
      "keeps the inline-flex display for %s",
      controlSize => {
        render(<BaseButton {...getProps({ controlSize })}>Hello</BaseButton>)

        expect(screen.getByRole("button")).toHaveStyle("display: inline-flex")
      }
    )

    it("uses compact vertical padding for medium", () => {
      const { spacing } = lightTheme.emotion
      render(
        <BaseButton
          {...getProps({
            size: BaseButtonSize.SMALL,
            controlSize: "medium",
          })}
        >
          Hello
        </BaseButton>
      )

      const button = screen.getByRole("button")
      expect(button).toHaveStyle(`padding-block: ${spacing.threeXS}`)
      expect(button).toHaveStyle(`padding-inline: ${spacing.md}`)
    })

    it("keeps tertiary buttons padding-free while applying the height", () => {
      render(
        <BaseButton
          {...getProps({
            kind: BaseButtonKind.TERTIARY,
            controlSize: "medium",
          })}
        >
          Hello
        </BaseButton>
      )

      const button = screen.getByRole("button")
      expect(button).toHaveStyle("padding: 0")
      expect(button).toHaveStyle(
        `min-height: ${lightTheme.emotion.sizes.buttonHeightMedium}`
      )
    })
  })

  it("renders disabled buttons correctly", () => {
    render(<BaseButton {...getProps({ disabled: true })}>Hello</BaseButton>)

    const buttonWidget = screen.getByRole("button")
    expect(buttonWidget).toBeDisabled()
  })

  it("calls onClick when button is clicked", async () => {
    const user = userEvent.setup()
    const onClick = vi.fn()
    render(<BaseButton {...getProps({ onClick })}>Hello</BaseButton>)
    const buttonWidget = screen.getByRole("button")
    await user.click(buttonWidget)

    expect(onClick).toHaveBeenCalled()
  })

  it("does not use container width by default", () => {
    render(<BaseButton {...getProps()}>Hello</BaseButton>)

    const buttonWidget = screen.getByRole("button")
    expect(buttonWidget).toHaveStyle("width: auto")
  })

  it("renders use container width buttons correctly", () => {
    render(
      <BaseButton {...getProps({ containerWidth: true })}>Hello</BaseButton>
    )

    const buttonWidget = screen.getByRole("button")
    expect(buttonWidget).toHaveStyle("width: 100%")
  })

  it("omits an empty aria-label so visible text remains the accessible name", () => {
    render(<BaseButton {...getProps({ "aria-label": "" })}>Hello</BaseButton>)

    const buttonWidget = screen.getByRole("button", { name: "Hello" })
    expect(buttonWidget).not.toHaveAttribute("aria-label")
  })

  it("applies the tertiary active color when aria-expanded is true", () => {
    const activeColor = getTertiaryActiveColor(mockTheme.emotion)
    render(
      <>
        <BaseButton
          {...getProps({
            kind: BaseButtonKind.TERTIARY,
            "aria-expanded": true,
          })}
        >
          Open
        </BaseButton>
        <BaseButton
          {...getProps({
            kind: BaseButtonKind.TERTIARY,
            "aria-expanded": false,
          })}
        >
          Closed
        </BaseButton>
      </>
    )

    expect(screen.getByRole("button", { name: "Open" })).toHaveStyle({
      color: activeColor,
    })
    expect(screen.getByRole("button", { name: "Closed" })).not.toHaveStyle({
      color: activeColor,
    })
  })
})

describe("getTertiaryActiveColor", () => {
  const midGrayTheme = {
    ...darkTheme.emotion,
    colors: {
      ...darkTheme.emotion.colors,
      bgColor: "#b0b0b0",
      primary: "#004080",
    },
  }

  it("keeps the darkened primary color in the light theme", () => {
    const { primary } = lightTheme.emotion.colors

    expect(getTertiaryActiveColor(lightTheme.emotion)).toBe(
      darken(primary, 0.25)
    )
  })

  it.each([
    ["light", lightTheme.emotion],
    ["dark", darkTheme.emotion],
    ["mid-gray background with dark primary", midGrayTheme],
  ] as const)(
    "has more contrast against the background than the primary color (%s theme)",
    (_name, theme) => {
      const { primary, bgColor } = theme.colors

      expect(
        getContrast(getTertiaryActiveColor(theme), bgColor)
      ).toBeGreaterThan(getContrast(primary, bgColor))
    }
  )
})
