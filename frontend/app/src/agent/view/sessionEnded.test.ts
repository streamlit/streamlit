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

import { describe, expect, it, vi } from "vitest"

import type { McpViewHost } from "@streamlit/connection"

import { showNoticeWhenSessionEnds } from "./sessionEnded"

function setup(): { end: () => void } {
  document.body.innerHTML = '<div id="root"><p>The app</p></div>'
  let end = (): void => {}
  const host = {
    onSessionEnded: vi.fn((listener: () => void) => {
      end = listener
    }),
  } as unknown as McpViewHost
  showNoticeWhenSessionEnds(host)
  return { end: () => end() }
}

describe("showNoticeWhenSessionEnds", () => {
  it("shows nothing while the session lives", () => {
    setup()

    expect(document.querySelector('[role="alert"]')).toBeNull()
  })

  it("puts a notice over the app and dims the app", () => {
    const { end } = setup()

    end()

    const notice = document.body.firstElementChild as HTMLElement
    expect(notice).toHaveAttribute("role", "alert")
    expect(notice).toHaveTextContent("This session has ended")
    expect(notice.style.position).toBe("fixed")
    const app = document.getElementById("root")
    expect(app?.style.opacity).toBe("0.4")
    expect(app).toHaveTextContent("The app")
  })

  it("keeps the app readable to assistive technologies", () => {
    const { end } = setup()

    end()

    const app = document.getElementById("root")
    expect(app?.inert).toBeFalsy()
    expect(app).not.toHaveAttribute("aria-hidden")
  })
})
