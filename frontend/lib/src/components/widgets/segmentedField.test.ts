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

import { type ClipboardEvent, createElement } from "react"

import { screen } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"
import { createPortal } from "react-dom"

import { fireCopyEvent, render } from "~lib/test_util"

import {
  focusNearestSegmentOnMouseDown,
  hasPartiallyTypedField,
  setCopyEventText,
} from "./segmentedField"

describe("setCopyEventText", () => {
  function renderField(text: string | null): {
    inside: HTMLElement
    portaled: HTMLElement
  } {
    render(
      createElement(
        "div",
        {
          onCopy: (e: ClipboardEvent<HTMLElement>): void =>
            setCopyEventText(e, text),
        },
        createElement("span", { "data-testid": "inside" }),
        // React bubbles events from a portal to the parent in the React tree
        // even though the portal's DOM node is outside the field.
        createPortal(
          createElement("span", { "data-testid": "portaled" }),
          document.body
        )
      )
    )
    return {
      inside: screen.getByTestId("inside"),
      portaled: screen.getByTestId("portaled"),
    }
  }

  it("replaces the default copy for a copy inside the field", () => {
    const { inside } = renderField("01.11.2026")

    expect(fireCopyEvent(inside)).toEqual({
      text: "01.11.2026",
      defaultPrevented: true,
    })
  })

  it("leaves the default copy alone for null text", () => {
    const { inside } = renderField(null)

    expect(fireCopyEvent(inside)).toEqual({
      text: null,
      defaultPrevented: false,
    })
  })

  it.each(["spinbutton", "textbox"])(
    "leaves the default copy alone while a field is partially typed (role %s)",
    role => {
      render(
        createElement(
          "div",
          {
            onCopy: (e: ClipboardEvent<HTMLElement>): void =>
              setCopyEventText(e, "01.11.2026"),
          },
          createElement("span", {
            "data-testid": "filled",
            "data-type": "year",
            role,
          }),
          createElement("span", {
            "data-type": "month",
            "data-placeholder": "true",
            role,
          })
        )
      )

      expect(fireCopyEvent(screen.getByTestId("filled"))).toEqual({
        text: null,
        defaultPrevented: false,
      })
    }
  )

  it("leaves the default copy alone for a copy that bubbles from a portal", () => {
    const { portaled } = renderField("01.11.2026")

    expect(fireCopyEvent(portaled)).toEqual({
      text: null,
      defaultPrevented: false,
    })
  })
})

describe("focusNearestSegmentOnMouseDown", () => {
  const SEGMENT_WIDTH = 10

  /** Renders a field with segments at x = 0-10, 20-30 and 60-70. */
  function renderField(attrs: { "data-disabled"?: string } = {}): {
    segments: HTMLElement[]
    separator: HTMLElement
    button: HTMLElement
    press: (
      target: HTMLElement,
      clientX: number,
      keys?: "[MouseLeft>]" | "[MouseRight>]"
    ) => Promise<void>
  } {
    const user = userEvent.setup()
    render(
      createElement(
        "div",
        { onMouseDown: focusNearestSegmentOnMouseDown, ...attrs },
        [0, 20, 60].map(left =>
          createElement("div", {
            key: left,
            "data-testid": "segment",
            "data-type": "day",
            tabIndex: 0,
            ref: (el: HTMLElement | null): void => {
              if (el) {
                el.getBoundingClientRect = () =>
                  ({ left, right: left + SEGMENT_WIDTH }) as DOMRect
              }
            },
          })
        ),
        createElement("span", { "data-testid": "separator" }),
        createElement("button", { "data-testid": "button" })
      )
    )
    return {
      segments: screen.getAllByTestId("segment"),
      separator: screen.getByTestId("separator"),
      button: screen.getByTestId("button"),
      press: (target, clientX, keys = "[MouseLeft>]") =>
        user.pointer({
          keys,
          target,
          coords: { clientX },
        }),
    }
  }

  it.each([
    { clientX: -5, expectedIndex: 0 },
    { clientX: 14, expectedIndex: 0 },
    { clientX: 16, expectedIndex: 1 },
    { clientX: 45, expectedIndex: 1 },
    { clientX: 46, expectedIndex: 2 },
    { clientX: 500, expectedIndex: 2 },
  ])(
    "focuses segment $expectedIndex for a press at x=$clientX on the field wrapper",
    async ({ clientX, expectedIndex }) => {
      const { segments, separator, press } = renderField()

      await press(separator, clientX)

      expect(segments[expectedIndex]).toHaveFocus()
    }
  )

  it("leaves presses on a segment or button alone", async () => {
    const { segments, button, press } = renderField()

    // The press is far from the target, so redirecting would pick segment 2.
    await press(segments[0], 500)
    expect(segments[0]).toHaveFocus()

    await press(button, 500)
    expect(button).toHaveFocus()
    expect(segments[2]).not.toHaveFocus()
  })

  it("ignores non-primary buttons so the context menu still opens", async () => {
    const { segments, separator, press } = renderField()

    await press(separator, 5, "[MouseRight>]")

    expect(document.body).toHaveFocus()
    expect(segments[0]).not.toHaveFocus()
  })

  it("does nothing for a disabled field", async () => {
    const { segments, separator, press } = renderField({ "data-disabled": "" })

    await press(separator, 5)

    expect(document.body).toHaveFocus()
    expect(segments[0]).not.toHaveFocus()
  })

  it("leaves focus alone when the field has no segments", async () => {
    const user = userEvent.setup()
    render(
      createElement(
        "div",
        { onMouseDown: focusNearestSegmentOnMouseDown },
        createElement("span", { "data-testid": "separator" }, "–"),
        createElement("span", { "data-type": "literal" }, "/")
      )
    )

    await user.pointer({
      keys: "[MouseLeft>]",
      target: screen.getByTestId("separator"),
      coords: { clientX: 5 },
    })

    expect(document.body).toHaveFocus()
  })
})

describe("hasPartiallyTypedField", () => {
  it("returns false when there is no container", () => {
    expect(hasPartiallyTypedField(null)).toBe(false)
  })
})
