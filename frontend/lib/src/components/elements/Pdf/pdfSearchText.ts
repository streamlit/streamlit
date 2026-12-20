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

/** Class of every search match `<mark>` in a page's text layer. */
export const PDF_SEARCH_MATCH_CLASS = "stPdfSearchMatch"

/** Added to the `<mark>` of the current search match. */
export const PDF_SEARCH_CURRENT_MATCH_CLASS = "stPdfSearchMatchCurrent"

/** Attribute that identifies a match's `<mark>` in the text layer. */
export const PDF_SEARCH_MATCH_ID_ATTRIBUTE = "data-match-id"

/** One occurrence of the search query in the document. */
export interface PdfSearchMatch {
  pageIndex: number
  /** Index of the text item in the page's `getTextContent()` items. */
  itemIndex: number
  /** Offset of the match's first character in the item's text. */
  start: number
  /** Offset just past the match's last character in the item's text. */
  end: number
}

/** A match within one text item, with the ID its `<mark>` carries. */
export interface PdfSearchItemMatch {
  start: number
  end: number
  matchId: string
}

const HTML_ESCAPES: Readonly<Record<string, string>> = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
}

const HTML_SPECIAL_CHARACTERS = /[&<>"']/g

const REGEXP_SPECIAL_CHARACTERS = /[.*+?^${}()|[\]\\]/g

/** Escapes text so it can be inserted into HTML as text, never as markup. */
export function escapeHtml(text: string): string {
  return text.replaceAll(
    HTML_SPECIAL_CHARACTERS,
    char => HTML_ESCAPES[char] ?? char
  )
}

/**
 * Returns a pattern that finds `query` literally and case-insensitively.
 * The regular expression is an implementation detail: special characters in
 * the query match themselves.
 */
export function createSearchPattern(query: string): RegExp {
  return new RegExp(query.replaceAll(REGEXP_SPECIAL_CHARACTERS, "\\$&"), "giu")
}

/**
 * Finds `pattern` in one page's text items, in reading order.
 *
 * Each text item is searched on its own, so a match that spans two items is
 * not found. pdf.js splits text into items at line breaks and font changes,
 * for example where a phrase wraps onto the next line or a word is partly
 * bold.
 */
export function findPageMatches(
  pageIndex: number,
  itemTexts: readonly string[],
  pattern: RegExp
): PdfSearchMatch[] {
  const matches: PdfSearchMatch[] = []
  itemTexts.forEach((text, itemIndex) => {
    for (const match of text.matchAll(pattern)) {
      matches.push({
        pageIndex,
        itemIndex,
        start: match.index,
        end: match.index + match[0].length,
      })
    }
  })
  return matches
}

/**
 * Returns the HTML for one text item of a page's text layer, with each match
 * wrapped in a `<mark>`.
 *
 * pdf.js inserts the result as HTML, and the text comes from the PDF, which
 * may be untrusted (for example an upload). All text is HTML-escaped; only the
 * `<mark>` tags and their constant classes and IDs are markup.
 */
export function highlightTextItem(
  text: string,
  itemMatches: readonly PdfSearchItemMatch[],
  currentMatchId: string | null
): string {
  let html = ""
  let cursor = 0
  for (const { start, end, matchId } of itemMatches) {
    const className =
      matchId === currentMatchId
        ? `${PDF_SEARCH_MATCH_CLASS} ${PDF_SEARCH_CURRENT_MATCH_CLASS}`
        : PDF_SEARCH_MATCH_CLASS
    html += escapeHtml(text.slice(cursor, start))
    html += `<mark class="${className}" ${PDF_SEARCH_MATCH_ID_ATTRIBUTE}="${escapeHtml(matchId)}">`
    html += escapeHtml(text.slice(start, end))
    html += "</mark>"
    cursor = end
  }
  return html + escapeHtml(text.slice(cursor))
}
