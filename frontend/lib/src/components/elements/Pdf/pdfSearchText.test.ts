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
  createSearchPattern,
  escapeHtml,
  findPageMatches,
  highlightTextItem,
} from "./pdfSearchText"

/** Parses `html` the way pdf.js inserts a custom text renderer's output. */
const parseHtml = (html: string): HTMLElement => {
  const container = document.createElement("div")
  container.innerHTML = html
  return container
}

describe("escapeHtml", () => {
  it("escapes every character with a meaning in HTML", () => {
    expect(escapeHtml(`<a href="x" title='y'>&</a>`)).toBe(
      "&lt;a href=&quot;x&quot; title=&#39;y&#39;&gt;&amp;&lt;/a&gt;"
    )
  })

  it("leaves other text unchanged", () => {
    expect(escapeHtml("Q3 report — 100% ✓")).toBe("Q3 report — 100% ✓")
  })
})

describe("findPageMatches", () => {
  it("finds every case-insensitive match in each item", () => {
    const matches = findPageMatches(
      2,
      ["Fun fun", "nothing", "FUN"],
      createSearchPattern("fun")
    )

    expect(matches).toEqual([
      { pageIndex: 2, itemIndex: 0, start: 0, end: 3 },
      { pageIndex: 2, itemIndex: 0, start: 4, end: 7 },
      { pageIndex: 2, itemIndex: 2, start: 0, end: 3 },
    ])
  })

  it.each([
    ["a dot", "a.b", "axb a.b", [4]],
    ["brackets and a star", "[x]*", "x [x]*", [2]],
    ["a backslash", "C:\\docs", "C:\\docs", [0]],
    ["a dollar sign", "$5", "costs $5", [6]],
  ])("matches %s literally", (_label, query, text, expectedStarts) => {
    const matches = findPageMatches(0, [text], createSearchPattern(query))

    expect(matches.map(match => match.start)).toEqual(expectedStarts)
  })

  it("does not find a match that spans two items", () => {
    // pdf.js splits text into items at line breaks and font changes.
    expect(
      findPageMatches(0, ["annual re", "port"], createSearchPattern("report"))
    ).toEqual([])
  })

  it("does not count overlapping matches twice", () => {
    expect(
      findPageMatches(0, ["aaaa"], createSearchPattern("aa")).map(
        match => match.start
      )
    ).toEqual([0, 2])
  })
})

describe("highlightTextItem", () => {
  it("wraps each match in a mark and flags the current one", () => {
    const container = parseHtml(
      highlightTextItem(
        "Fun fun fun.",
        [
          { start: 0, end: 3, matchId: "1-0" },
          { start: 4, end: 7, matchId: "1-1" },
        ],
        "1-1"
      )
    )

    expect(container).toHaveTextContent("Fun fun fun.")
    const marks = Array.from(container.querySelectorAll("mark"))
    expect(marks.map(mark => mark.textContent)).toEqual(["Fun", "fun"])
    expect(marks.map(mark => mark.getAttribute("data-match-id"))).toEqual([
      "1-0",
      "1-1",
    ])
    expect(marks[0]).toHaveClass("stPdfSearchMatch")
    expect(marks[0]).not.toHaveClass("stPdfSearchMatchCurrent")
    expect(marks[1]).toHaveClass("stPdfSearchMatch", "stPdfSearchMatchCurrent")
  })

  it("returns the escaped text when the item has no match", () => {
    expect(highlightTextItem("a < b & c", [], null)).toBe("a &lt; b &amp; c")
  })

  it("never turns the PDF's text into markup", () => {
    const text = '<img src=x onerror="alert(1)"><script>alert(2)</script>'
    const html = highlightTextItem(
      text,
      [{ start: 1, end: 4, matchId: "1-0" }],
      "1-0"
    )
    const container = parseHtml(html)

    expect(html).not.toContain("<img")
    expect(html).not.toContain("<script")
    expect(container.querySelector("img, script")).toBeNull()
    expect(container).toHaveTextContent(text)
    expect(container.querySelector("mark")).toHaveTextContent("img")
  })
})
