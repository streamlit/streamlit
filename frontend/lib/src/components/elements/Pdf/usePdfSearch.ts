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
  type RefObject,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react"

import { getLogger } from "loglevel"
import type { PDFDocumentProxy } from "pdfjs-dist"
import type { PageProps } from "react-pdf"

import { useDebouncedCallback } from "~lib/hooks/useDebouncedCallback"

import {
  createSearchPattern,
  findPageMatches,
  highlightTextItem,
  PDF_SEARCH_CURRENT_MATCH_CLASS,
  PDF_SEARCH_MATCH_ID_ATTRIBUTE,
  type PdfSearchItemMatch,
  type PdfSearchMatch,
} from "./pdfSearchText"

const LOG = getLogger("Pdf")

/** Time after the last keystroke before the document is searched. */
const PDF_SEARCH_DEBOUNCE_MS = 200

type CustomTextRenderer = NonNullable<PageProps["customTextRenderer"]>

/**
 * The text of each page's text items, by document and page index. Pages are
 * read the first time a search reaches them and reused by later searches.
 */
const pageTextCache = new WeakMap<
  PDFDocumentProxy,
  Map<number, Promise<string[]>>
>()

/**
 * Returns the text of each of a page's text items, indexed like the items
 * react-pdf passes to `customTextRenderer` (both use `getTextContent()`).
 */
function getPageItemTexts(
  pdfDocument: PDFDocumentProxy,
  pageIndex: number
): Promise<string[]> {
  let documentCache = pageTextCache.get(pdfDocument)
  if (documentCache === undefined) {
    documentCache = new Map()
    pageTextCache.set(pdfDocument, documentCache)
  }
  const cached = documentCache.get(pageIndex)
  if (cached !== undefined) {
    return cached
  }

  const itemTexts = pdfDocument
    .getPage(pageIndex + 1)
    .then(page => page.getTextContent())
    .then(({ items }) => items.map(item => ("str" in item ? item.str : "")))
  documentCache.set(pageIndex, itemTexts)
  // Forget a failed read so the next search tries the page again.
  const cache = documentCache
  void itemTexts.catch(() => {
    cache.delete(pageIndex)
  })
  return itemTexts
}

/** A blank query searches nothing; other queries are searched as typed. */
function normalizeQuery(query: string): string {
  return query.trim() === "" ? "" : query
}

function getMatchId(generation: number, matchIndex: number): string {
  return `${generation}-${matchIndex}`
}

function findMark(scrollArea: HTMLElement, matchId: string): Element | null {
  return scrollArea.querySelector(
    `[${PDF_SEARCH_MATCH_ID_ATTRIBUTE}="${matchId}"]`
  )
}

/**
 * Moves the current-match class to the `<mark>` of `matchId` in the text
 * layers that are rendered. Text layers rendered later get the class from
 * the text renderer.
 */
function markCurrentMatch(
  scrollArea: HTMLElement,
  matchId: string | null
): void {
  for (const mark of scrollArea.querySelectorAll(
    `.${PDF_SEARCH_CURRENT_MATCH_CLASS}`
  )) {
    mark.classList.remove(PDF_SEARCH_CURRENT_MATCH_CLASS)
  }
  if (matchId !== null) {
    findMark(scrollArea, matchId)?.classList.add(
      PDF_SEARCH_CURRENT_MATCH_CLASS
    )
  }
}

/**
 * Scrolls `scrollArea` so `mark` is vertically centered, and horizontally
 * centered when it is out of view (zoomed-in pages). Only the viewer scrolls,
 * never the app around it.
 */
function scrollMarkIntoView(scrollArea: HTMLElement, mark: Element): void {
  // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Runs once per search navigation.
  const areaRect = scrollArea.getBoundingClientRect()
  // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Runs once per search navigation.
  const markRect = mark.getBoundingClientRect()
  scrollArea.scrollTop +=
    markRect.top - areaRect.top - (areaRect.height - markRect.height) / 2
  if (markRect.left < areaRect.left || markRect.right > areaRect.right) {
    scrollArea.scrollLeft +=
      markRect.left - areaRect.left - (areaRect.width - markRect.width) / 2
  }
}

/** The matches of one finished search. */
interface PdfSearchResults {
  /** The query that was searched. */
  query: string
  /** Distinguishes this search's `<mark>` IDs from those of earlier ones. */
  generation: number
  matches: readonly PdfSearchMatch[]
}

/** The search that is reading the document's pages. */
interface RunningSearch {
  query: string
  /** Drops the search's results, without waiting for React to re-render. */
  cancel: () => void
}

/** A match to scroll to once its page's text layer has rendered. */
interface PendingReveal {
  matchId: string
  pageIndex: number
}

interface UsePdfSearchArgs {
  /** The loaded document, or null while it loads or after it failed. */
  pdfDocument: PDFDocumentProxy | null
  /** The viewer's scroll box, which holds the rendered pages. */
  scrollAreaRef: RefObject<HTMLElement | null>
  /** Scrolls the virtualized page list so the page gets rendered. */
  ensurePageRendered: (pageIndex: number) => void
}

export interface PdfSearchState {
  /** The text in the search input. */
  query: string
  setQuery: (query: string) => void
  /**
   * Number of matches of the latest finished search, or undefined when the
   * query is blank or no search has finished yet.
   */
  matchCount: number | undefined
  /** Index of the current match, or -1 without matches. */
  currentMatchIndex: number
  /**
   * Handles Enter in the search input: searches right away when the query
   * changed since the last search, and otherwise moves to the next match (or
   * the previous one with `isBackward`).
   */
  submit: (isBackward: boolean) => void
  goToNextMatch: () => void
  goToPreviousMatch: () => void
  /** Clears the query and the highlights. */
  reset: () => void
  /** Highlights the matches; undefined when there is nothing to highlight. */
  customTextRenderer: CustomTextRenderer | undefined
  /** Call when a page's text layer has rendered. Stable across renders. */
  handleTextLayerRendered: (pageIndex: number) => void
}

/**
 * Searches a PDF document's text and highlights the matches in the pages'
 * text layers.
 *
 * The query is matched case-insensitively within each text item (see
 * `findPageMatches`). Pages are read lazily and cached per document. Typing
 * is debounced, and the results of a search are dropped when the query is
 * edited or the document changes before it finishes.
 */
export function usePdfSearch({
  pdfDocument,
  scrollAreaRef,
  ensurePageRendered,
}: UsePdfSearchArgs): PdfSearchState {
  const [query, setQueryState] = useState("")
  /** The debounced, normalized query that is searched. */
  const [searchQuery, setSearchQuery] = useState("")
  /** The results shown, from the latest finished search. */
  const [results, setResults] = useState<PdfSearchResults | null>(null)
  const [currentMatchIndex, setCurrentMatchIndex] = useState(-1)

  const generationRef = useRef(0)
  /** The search that is reading pages, or null when none is. */
  const runningSearchRef = useRef<RunningSearch | null>(null)
  /**
   * The current match's `<mark>` ID. The text renderer reads it when a page's
   * text layer renders, so moving between matches doesn't re-render the text
   * layers that are already shown (which would make the highlights flicker).
   */
  const currentMatchIdRef = useRef<string | null>(null)
  const pendingRevealRef = useRef<PendingReveal | null>(null)
  // Read through a ref so a new callback never restarts a running search.
  const ensurePageRenderedRef = useRef(ensurePageRendered)
  useEffect(() => {
    ensurePageRenderedRef.current = ensurePageRendered
  }, [ensurePageRendered])

  const {
    debouncedCallback: setSearchQueryDebounced,
    cancel: cancelSearchQueryUpdate,
    flush: flushSearchQueryUpdate,
  } = useDebouncedCallback(setSearchQuery, PDF_SEARCH_DEBOUNCE_MS)

  const revealMatch = useCallback(
    (matchId: string, pageIndex: number): void => {
      const scrollArea = scrollAreaRef.current
      if (!scrollArea) {
        return
      }
      const mark = findMark(scrollArea, matchId)
      if (mark) {
        pendingRevealRef.current = null
        scrollMarkIntoView(scrollArea, mark)
        return
      }
      // The match's page is not rendered yet, or still shows the highlights
      // of an earlier search. Scroll once its text layer renders.
      pendingRevealRef.current = { matchId, pageIndex }
      ensurePageRenderedRef.current(pageIndex)
    },
    [scrollAreaRef]
  )

  const selectMatch = useCallback(
    (
      matchIndex: number,
      generation: number,
      matches: readonly PdfSearchMatch[]
    ): void => {
      setCurrentMatchIndex(matchIndex)
      const match = matchIndex < 0 ? undefined : matches.at(matchIndex)
      const matchId =
        match === undefined ? null : getMatchId(generation, matchIndex)
      currentMatchIdRef.current = matchId
      pendingRevealRef.current = null
      const scrollArea = scrollAreaRef.current
      if (scrollArea) {
        markCurrentMatch(scrollArea, matchId)
      }
      if (match !== undefined && matchId !== null) {
        revealMatch(matchId, match.pageIndex)
      }
    },
    [scrollAreaRef, revealMatch]
  )

  useEffect(() => {
    if (pdfDocument === null || searchQuery === "") {
      return
    }
    let isStale = false
    runningSearchRef.current = {
      query: searchQuery,
      cancel: () => {
        isStale = true
      },
    }
    const pattern = createSearchPattern(searchQuery)

    const search = async (): Promise<void> => {
      const matches: PdfSearchMatch[] = []
      for (let pageIndex = 0; pageIndex < pdfDocument.numPages; pageIndex++) {
        let itemTexts: string[] = []
        try {
          itemTexts = await getPageItemTexts(pdfDocument, pageIndex)
        } catch (error) {
          if (!isStale) {
            LOG.warn(`Could not read the text of page ${pageIndex + 1}`, error)
          }
        }
        // A newer query, a closed search bar, or a new document replaced
        // this search.
        if (isStale) {
          return
        }
        matches.push(...findPageMatches(pageIndex, itemTexts, pattern))
      }

      runningSearchRef.current = null
      generationRef.current += 1
      const generation = generationRef.current
      setResults({ query: searchQuery, generation, matches })
      selectMatch(matches.length > 0 ? 0 : -1, generation, matches)
    }

    void search()
    return () => {
      isStale = true
      runningSearchRef.current = null
    }
  }, [pdfDocument, searchQuery, selectMatch])

  /** Stops the running search and removes the highlights and match count. */
  const clearResults = useCallback((): void => {
    runningSearchRef.current?.cancel()
    runningSearchRef.current = null
    setSearchQuery("")
    setResults(null)
    setCurrentMatchIndex(-1)
    currentMatchIdRef.current = null
    pendingRevealRef.current = null
  }, [])

  const setQuery = useCallback(
    (nextQuery: string): void => {
      setQueryState(nextQuery)
      const normalizedQuery = normalizeQuery(nextQuery)
      if (normalizedQuery === "") {
        // Clear the highlights right away instead of after the debounce.
        cancelSearchQueryUpdate()
        clearResults()
        return
      }
      const runningQuery = runningSearchRef.current?.query
      if (runningQuery !== undefined && runningQuery !== normalizedQuery) {
        // Drop the running search right away, so its results don't show (and
        // scroll the viewer) while the edited query is debounced.
        clearResults()
      }
      setSearchQueryDebounced(normalizedQuery)
    },
    [cancelSearchQueryUpdate, clearResults, setSearchQueryDebounced]
  )

  const goToMatch = useCallback(
    (offset: 1 | -1): void => {
      if (results === null || results.matches.length === 0) {
        return
      }
      const { matches, generation } = results
      const nextIndex =
        (currentMatchIndex + offset + matches.length) % matches.length
      selectMatch(nextIndex, generation, matches)
    },
    [results, currentMatchIndex, selectMatch]
  )

  const goToNextMatch = useCallback((): void => {
    goToMatch(1)
  }, [goToMatch])

  const goToPreviousMatch = useCallback((): void => {
    goToMatch(-1)
  }, [goToMatch])

  const submit = useCallback(
    (isBackward: boolean): void => {
      if (results?.query !== normalizeQuery(query)) {
        // The shown results are for an earlier query. Search now; the first
        // match is shown once the search finishes.
        flushSearchQueryUpdate()
        return
      }
      goToMatch(isBackward ? -1 : 1)
    },
    [results, query, flushSearchQueryUpdate, goToMatch]
  )

  const reset = useCallback((): void => {
    cancelSearchQueryUpdate()
    setQueryState("")
    clearResults()
  }, [cancelSearchQueryUpdate, clearResults])

  const customTextRenderer = useMemo((): CustomTextRenderer | undefined => {
    if (results === null) {
      return undefined
    }
    const matchesByItem = new Map<string, PdfSearchItemMatch[]>()
    results.matches.forEach((match, matchIndex) => {
      const key = `${match.pageIndex}:${match.itemIndex}`
      const itemMatches = matchesByItem.get(key) ?? []
      itemMatches.push({
        start: match.start,
        end: match.end,
        matchId: getMatchId(results.generation, matchIndex),
      })
      matchesByItem.set(key, itemMatches)
    })
    return ({ pageIndex, itemIndex, str }) =>
      highlightTextItem(
        str,
        matchesByItem.get(`${pageIndex}:${itemIndex}`) ?? [],
        currentMatchIdRef.current
      )
  }, [results])

  const handleTextLayerRendered = useCallback(
    (pageIndex: number): void => {
      const pendingReveal = pendingRevealRef.current
      const scrollArea = scrollAreaRef.current
      if (pendingReveal?.pageIndex !== pageIndex || !scrollArea) {
        return
      }
      const mark = findMark(scrollArea, pendingReveal.matchId)
      if (mark) {
        pendingRevealRef.current = null
        scrollMarkIntoView(scrollArea, mark)
      }
    },
    [scrollAreaRef]
  )

  return {
    query,
    setQuery,
    matchCount: results?.matches.length,
    currentMatchIndex,
    submit,
    goToNextMatch,
    goToPreviousMatch,
    reset,
    customTextRenderer,
    handleTextLayerRendered,
  }
}
