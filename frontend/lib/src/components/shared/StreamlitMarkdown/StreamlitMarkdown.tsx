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
  createContext,
  type CSSProperties,
  type FC,
  type HTMLProps,
  type JSX,
  lazy,
  memo,
  type ReactElement,
  type ReactNode,
  Suspense,
  useCallback,
  useContext,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"

import slugify from "@sindresorhus/slugify"
import { parseToRgba } from "color2k"
import type { Element, Root as HastRoot } from "hast"
import { omit, once } from "lodash-es"
import type { Emphasis, Root as MdastRoot, Text } from "mdast"
import { findAndReplace } from "mdast-util-find-and-replace"
import { Link2 as LinkIcon } from "react-feather"
import ReactMarkdown, {
  type Components,
  type Options as ReactMarkdownProps,
} from "react-markdown"
import remarkDirective from "remark-directive"
import remarkGfm from "remark-gfm"
import remarkMathPlugin from "remark-math"
import remend, { type RemendHandler } from "remend"
import type { PluggableList } from "unified"
import { visit } from "unist-util-visit"
import xxhash from "xxhashjs"

import { isNullOrEmptyString } from "@streamlit/utils"

import streamlitLogo from "~lib/assets/img/streamlit-logo/streamlit-mark-color.svg"
import IsDialogContext from "~lib/components/core/IsDialogContext"
import IsSidebarContext from "~lib/components/core/IsSidebarContext"
import { StyledInlineCode } from "~lib/components/elements/CodeBlock/styled-components"
import { StyledSquareSkeleton } from "~lib/components/elements/Skeleton/styled-components"
import ErrorBoundary from "~lib/components/shared/ErrorBoundary/ErrorBoundary"
import { InlineTooltipIcon } from "~lib/components/shared/TooltipIcon/TooltipIcon"
import { useCrossOriginAttribute } from "~lib/hooks/useCrossOriginAttribute"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import {
  MARKDOWN_ELLIPSIS_CLASS,
  useLabelTitleTooltip,
} from "~lib/hooks/useLabelTitleTooltip"
import {
  getMarkdownTextColors,
  getThemeBackgroundColors,
} from "~lib/theme/getColors"
import type { EmotionTheme } from "~lib/theme/types"
import { convertRemToPx } from "~lib/theme/utils"
import { BLOCKED_LINK_URI, isDangerousLinkUri } from "~lib/util/UriUtil"

import {
  StyledHeadingActionElements,
  StyledHeadingText,
  StyledHeadingWithActionElements,
  StyledHelpIconWrapper,
  StyledLinkIcon,
  StyledPreWrapper,
  StyledStreamlitMarkdown,
} from "./styled-components"
import {
  type EmojiPlugin,
  isLoadedPlugin,
  type KatexPlugin,
  loadKatexPlugin,
  loadRehypeRaw,
  loadRemarkEmoji,
  type RawPlugin,
  type RemarkPluginFactory,
  useLazyPlugin,
  wrapRehypePlugin,
  wrapRemarkPlugin,
} from "./utils"

const StreamlitSyntaxHighlighter = lazy(
  () => import("~lib/components/elements/CodeBlock/StreamlitSyntaxHighlighter")
)

const MermaidChart = lazy(() =>
  import("./MermaidChart").then(module => ({
    default: module.MermaidChart,
  }))
)

/**
 * Heuristic to determine if the markdown source contains emoji shortcodes that require remark-emoji.
 * Checks for patterns like :emoji_name: but excludes Streamlit's custom :material/ and
 * :streamlit: syntax which are handled separately.
 * Supports shortcodes with special characters like :+1:, :-1:, etc.
 *
 * @param source - The markdown source string to check
 * @returns true if emoji shortcodes are detected, false otherwise
 */
export function containsEmojiShortcodes(source: string): boolean {
  return /:(?!material\/|streamlit:)[\w+-][\w_+-]*:/.test(source)
}

/**
 * Approximates the Markdown that hides `$` signs from math parsing. One regex
 * scans left to right like the parser, so an escaped backtick doesn't open
 * code and a backslash inside code doesn't escape anything:
 * - a fenced code block that starts a line (indented up to 3 spaces). An
 *   unclosed fence, common while streaming, runs to the end of the source.
 * - single-line inline code: a backtick run, content without backticks, and a
 *   backtick run of the same length
 * - a backslash that escapes a backslash, `$`, or backtick
 *
 * This isn't a full CommonMark code matcher: indented code blocks, fences
 * inside blockquotes or nested lists, and inline code that contains backticks
 * aren't matched. Their `$` signs stay in the check, which can only turn math
 * parsing on (never hide a real formula).
 */
const CODE_OR_ESCAPE_PATTERN =
  /(?<=^|\n) {0,3}(`{3,}|~{3,})[\s\S]*?(?:\n[ \t]*\1|$)|(?<!`)(`+)[^`\n]+\2(?!`)|\\[\\$`]/g

/**
 * Display math: a run of two or more `$`, then content, then another `$$`. A
 * lone run like "$$$$" (price tiers) doesn't count.
 */
const DISPLAY_MATH_PATTERN = /(?<!\$)\$\$+(?!\$)[\s\S]*?\$\$/

/**
 * Inline math, following Pandoc's rule so dollar amounts like "$5 and $10" or
 * "$5-$10" don't count as a formula:
 * - the opening `$` is followed by a non-space
 * - the closing `$` is preceded by a non-space and not followed by a digit
 */
const INLINE_MATH_PATTERN = /(?<!\$)\$(?![\s$])[^$\n]*?[^\s$]\$(?!\d)/

/**
 * While streaming, a possible dollar amount cut off at its closing `$`, as in
 * "$5-$" before "10" arrives. It matches the last `$` pair when:
 * - the span starts with a digit and has no LaTeX markers (`\`, `^`, `{`, `}`,
 *   `=`), so a formula like "$2^n$" still counts
 * - only non-space characters follow the closing `$`, such as closing `**`
 *   from remend or a `st.write_stream` cursor
 * Capture group 1 is the span without that closing `$`.
 */
const UNFINISHED_AMOUNT_PATTERN = /(\$\d[^$\n\\^{}=]*)\$(?=[^\s$]*$)/

/**
 * Detects whether the markdown source contains a math formula, ignoring `$` in
 * code and escaped `\$`. RenderedMarkdown runs remark-math and KaTeX only when
 * this returns true, so dollar signs in text without a formula stay plain.
 *
 * @param source - The markdown source string to check
 * @param options - Detection options
 * @param options.isStreaming - Whether more content may still be appended. If
 *   so, a span that may still turn into a dollar amount doesn't count yet.
 * @returns true if math syntax is detected, false otherwise
 */
export function containsMathSyntax(
  source: string,
  { isStreaming = false }: { isStreaming?: boolean } = {}
): boolean {
  if (!source.includes("$")) {
    return false
  }
  // Replace code and escapes with a placeholder that is neither a space nor
  // a `$`, so they count as plain text next to a delimiter.
  const text = source.replaceAll(CODE_OR_ESCAPE_PATTERN, "_")
  if (DISPLAY_MATH_PATTERN.test(text)) {
    return true
  }
  const inlineText = isStreaming
    ? text.replace(UNFINISHED_AMOUNT_PATTERN, "$1")
    : text
  return INLINE_MATH_PATTERN.test(inlineText)
}

export enum Tags {
  H1 = "h1",
  H2 = "h2",
  H3 = "h3",
}

export interface Props {
  /**
   * The Markdown formatted text to render.
   */
  source: string

  /**
   * True if HTML is allowed in the source string. If this is false,
   * any HTML will be escaped in the output.
   */
  allowHTML: boolean
  style?: CSSProperties
  isCaption?: boolean

  /**
   * Indicates widget labels & restricts allowed elements
   */
  isLabel?: boolean

  /**
   * Make the label bold
   */
  boldLabel?: boolean

  /**
   * Does not allow links
   */
  disableLinks?: boolean

  /**
   * Toast has smaller font sizing & special CSS
   */
  isToast?: boolean

  /**
   * Inherit font family, size, and weight from parent
   */
  inheritFont?: boolean

  /**
   * Inherit line height from parent when truncating text
   */
  inheritLineHeight?: boolean

  /**
   * Optional help text for inline help tooltips.
   * When present, :help[] markers in the source will use this text.
   */
  helpText?: string

  /**
   * Truncate text with ellipsis when it overflows the container.
   * Useful for single-line text that should not wrap, such as metric labels.
   */
  truncate?: boolean

  /**
   * Enables unterminated markdown completion (via remend) during streaming.
   */
  unterminatedParsing?: boolean

  /**
   * When true, headers (h1-h6) keep their `id` for deep linking but the
   * visible anchor link icon is not rendered.
   */
  hideAnchors?: boolean

  /**
   * Standalone horizontal rule (`st.divider` or a markdown body that is only
   * a thematic break). Skips the body-markdown negative bottom margin so space
   * above and below the rule stays equal.
   */
  isDivider?: boolean

  /**
   * CSS length for the space above and below a standalone divider's rule.
   * Defaults to `2em`.
   */
  dividerGap?: string
}

/**
 * Inline mdast node that mdast-util-to-hast turns into a specific HTML element
 * via `data.hName`. This must not be `type: "text"`: mdast-util-find-and-replace
 * merges adjacent text nodes, which would drop these fields and neighboring copy.
 * `emphasis` is a phrasing node whose hast handler applies the `data.h*` fields.
 * @see https://github.com/syntax-tree/mdast-util-to-hast#fields-on-nodes
 */
interface MdastInlineHastNode {
  type: "emphasis"
  children: Emphasis["children"]
  data: {
    hName: string
    hProperties: Record<string, string>
    hChildren?: Array<{ type: string; value: string }>
  }
}

/**
 * A rehype plugin to add an `inline` property to code blocks.
 * This is used to distinguish between inline code and code blocks.
 * It is needed for versions of react-markdown from v9 onwards.
 */
function rehypeSetCodeInlineProperty() {
  return (tree: HastRoot) => {
    visit(tree, "element", (node: Element, _index, parent) => {
      if (node.tagName !== "code") {
        return
      }

      if (parent?.type === "element" && parent.tagName === "pre") {
        node.properties = { ...node.properties, inline: false }
      } else {
        node.properties = { ...node.properties, inline: true }
      }
    })
  }
}

/**
 * Creates a URL-friendly anchor ID from a text string.
 *
 * @param text {string | null} - The text to convert into an anchor ID. Can be null.
 * @returns A URL-safe string suitable for use as an HTML anchor ID:
 *   - If text is null or empty, returns an empty string
 *   - If text contains valid characters that can be slugified, returns a version using `@sindresorhus/slugify`
 *   - If slugification results in an empty string, falls back to an xxhash of the original text
 *
 * @example
 * createAnchorFromText("Hello World!") // Returns "hello-world"
 * createAnchorFromText("---") // Returns xxhash of "---"
 * createAnchorFromText(null) // Returns ""
 */
export function createAnchorFromText(text: string | null): string {
  if (isNullOrEmptyString(text)) {
    return ""
  }

  /**
   * @see https://www.npmjs.com/package/@sindresorhus/slugify
   * @see https://www.npmjs.com/package/@sindresorhus/transliterate
   */
  const newAnchor = slugify(text)

  if (newAnchor.length > 0) {
    return newAnchor
  }

  // If slugify is not able to create a slug, fallback to hash
  return xxhash.h32(text, 0xabcd).toString(16)
}

/**
 * Transforms link URIs for markdown rendering.
 *
 * Uses a blocklist approach instead of React Markdown's default allowlist
 * (defaultUrlTransform) to preserve compatibility with data: URLs and other
 * custom schemes that Streamlit users rely on (e.g., inline images, PDFs).
 * Only explicitly dangerous schemes (javascript:, vbscript:) are blocked.
 *
 * Blocked URLs return "#" (BLOCKED_LINK_URI) instead of "" to prevent
 * navigation. An empty href combined with target="_blank" would open the
 * current page in a new tab.
 */
function transformLinkUri(href: string): string {
  return isDangerousLinkUri(href) ? BLOCKED_LINK_URI : href
}

// wrapping in `once` ensures we only scroll once
const scrollNodeIntoView = once((node: HTMLElement): void => {
  node.scrollIntoView(true)
})

/** Selects the heading body text used for aria-labelledby and auto-anchor slugs. */
const HEADING_TEXT_SELECTOR = "[data-heading-text]"

interface HeadingActionElements {
  elementId?: string
  help?: string
  hideAnchor?: boolean
}

const HeaderActionElements: FC<HeadingActionElements> = ({
  elementId,
  help,
  hideAnchor = false,
}) => {
  const theme = useEmotionTheme()
  if (isNullOrEmptyString(help) && hideAnchor) {
    return null
  }

  return (
    <StyledHeadingActionElements data-testid="stHeaderActionElements">
      {!isNullOrEmptyString(help) && <InlineTooltipIcon content={help} />}
      {!isNullOrEmptyString(elementId) && !hideAnchor && (
        <StyledLinkIcon href={`#${elementId}`} aria-label="Link to heading">
          <LinkIcon
            // Convert size to px because using rem works but logs a console
            // error (at least on webkit)
            size={convertRemToPx(theme.iconSizes.base)}
            aria-hidden="true"
          />
        </StyledLinkIcon>
      )}
    </StyledHeadingActionElements>
  )
}

interface HeadingWithActionElementsProps {
  tag: string
  anchor?: string
  hideAnchor?: boolean
  children: ReactNode[] | ReactNode
  tagProps?: HTMLProps<HTMLHeadingElement>
  help?: string
  /** Optional decorative leading icon rendered inside the heading tag. */
  icon?: ReactNode
  /**
   * When true, the heading text stays on one line and ellipsizes.
   * Action icons remain visible.
   */
  truncate?: boolean
}

export const HeadingWithActionElements: FC<HeadingWithActionElementsProps> = ({
  tag,
  anchor: propsAnchor,
  help,
  hideAnchor = false,
  children,
  tagProps,
  icon,
  truncate = false,
}) => {
  const isInSidebar = useContext(IsSidebarContext)
  const isInDialog = useContext(IsDialogContext)
  const [elementId, setElementId] = useState(propsAnchor)
  const nodeRef = useRef<HTMLElement | null>(null)

  /**
   * Set the heading id from `propsAnchor` or the node's textContent, then scroll
   * the node into view if that id matches the current URL hash. Shared by the
   * mount-time ref callback and the rerun effect below so the two paths cannot
   * drift apart.
   *
   * Use the body-text span so a decorative leading icon or action icons do
   * not affect the auto-generated anchor slug.
   */
  const applyAnchor = useCallback(
    (node: HTMLElement): void => {
      const textSource = node.querySelector<HTMLElement>(HEADING_TEXT_SELECTOR)
      // When the anchor is missing or empty, generate it from the heading text.
      const anchor = isNullOrEmptyString(propsAnchor)
        ? createAnchorFromText(textSource?.textContent ?? null)
        : propsAnchor
      setElementId(anchor)
      const windowHash = window.location.hash.slice(1)
      if (windowHash && windowHash === anchor) {
        scrollNodeIntoView(node)
      }
    },
    [propsAnchor]
  )

  const ref = useCallback(
    (node: HTMLElement | null) => {
      nodeRef.current = node
      if (node === null) {
        return
      }
      applyAnchor(node)
    },
    [applyAnchor]
  )

  // Re-derive the anchor when heading text changes across reruns. The ref
  // callback only fires on mount or when propsAnchor changes; when only the text
  // content changes, React reuses the DOM node and the callback never re-fires.
  // Skipped when propsAnchor is set, since an explicit anchor never depends on
  // the text.
  //
  // useLayoutEffect (not useEffect) so the re-derived id is committed before
  // paint; otherwise a frame can render with the previous hash link.
  useLayoutEffect(() => {
    const node = nodeRef.current
    if (!node || !isNullOrEmptyString(propsAnchor)) {
      return
    }
    applyAnchor(node)
  }, [children, propsAnchor, applyAnchor])

  const isInSidebarOrDialog = isInSidebar || isInDialog
  // Title is derived from the rendered DOM (children are React nodes).
  // Pass `tag` as the identity key so a same-path title→header swap
  // (h1→h2) re-attaches the observer to the new heading node.
  const { titleRef, labelTextRef } = useLabelTitleTooltip<HTMLSpanElement>(
    truncate,
    tag
  )

  const actionElements = (
    <HeaderActionElements
      elementId={elementId}
      help={help}
      hideAnchor={hideAnchor || isInSidebarOrDialog}
    />
  )

  // Accessibility:
  // Headings can contain action elements (help tooltip, anchor link) and an
  // optional decorative leading icon. Those are rendered inside the <h*> for
  // layout, but must not become part of the heading's accessible name.
  //
  // The body is always wrapped in a data-heading-text span so auto-anchor
  // slugs ignore the icon and action elements. aria-labelledby points at that
  // span when action elements are present so the accessible name stays the
  // visible heading text. The leading icon is aria-hidden, so it is not part
  // of this condition.
  //
  // useId() keeps the label span id unique even when headings share an anchor slug.
  //
  // Set aria-labelledby when action elements are present:
  // - help: tooltip can appear even in sidebar/dialog (no heading id/anchor)
  // - anchor icon: only when we have an elementId and it's not hidden
  const rawHeadingTextId = useId()
  const headingTextId =
    !isNullOrEmptyString(help) ||
    (!isNullOrEmptyString(elementId) && !hideAnchor && !isInSidebarOrDialog)
      ? rawHeadingTextId
      : undefined

  const idAttribute = isNullOrEmptyString(elementId) ? {} : { id: elementId }
  const ariaLabelledbyAttribute =
    headingTextId !== undefined ? { "aria-labelledby": headingTextId } : {}
  const mergedAttributes = {
    ...(isInSidebarOrDialog ? {} : { ref, ...idAttribute }),
    ...ariaLabelledbyAttribute,
  }
  const Tag = tag
  const headingText = (
    <StyledHeadingText
      id={headingTextId}
      ref={titleRef}
      $truncate={truncate}
      data-heading-text=""
    >
      {truncate ? (
        <span ref={labelTextRef} style={{ display: "contents" }}>
          {children}
        </span>
      ) : (
        children
      )}
    </StyledHeadingText>
  )
  // We nest the action-elements (tooltip, link-icon) into the header element (e.g. h1),
  // so that it appears inline. For context: we also tried setting the h's display attribute to 'inline', but
  // then we would need to add padding to the outer container and fiddle with the vertical alignment.
  //
  // On the wrapping path the leading icon is inline so wrapping and
  // text-align match markdown icons. wrap=False makes the heading a flex
  // row: the icon stays start-chrome, the body ellipsizes, and actions
  // stay trailing. The labelled body span keeps the glyph out of the
  // accessible name and auto-anchor slug.
  const headerElementWithActions = (
    <Tag {...tagProps} {...mergedAttributes}>
      {icon}
      {headingText}
      {actionElements}
    </Tag>
  )

  // Truncated headings need this wrapper to ellipsize, including in the
  // sidebar and dialog. Skip it otherwise so those contexts stay unstyled.
  if (isInSidebarOrDialog && !truncate) {
    return headerElementWithActions
  }

  return (
    <StyledHeadingWithActionElements
      $truncate={truncate}
      data-testid="stHeadingWithActionElements"
    >
      {headerElementWithActions}
    </StyledHeadingWithActionElements>
  )
}

type HeadingProps = JSX.IntrinsicElements["h1"] &
  ReactMarkdownProps & {
    level: number
    "data-anchor"?: string
    node: Element
  }

/**
 * Context to indicate if markdown is being streamed (unterminatedParsing mode).
 * When true, mermaid code blocks render as syntax-highlighted code instead of diagrams.
 * This prevents flickering and error states from partial/incomplete diagram source.
 */
const StreamingContext = createContext<boolean>(false)
StreamingContext.displayName = "StreamingContext"

/**
 * Context that controls whether anchor link icons render next to markdown
 * headings. Heading `id` attributes are still set when this is true, so URL
 * fragment deep links keep working.
 */
const HideAnchorsContext = createContext<boolean>(false)
HideAnchorsContext.displayName = "HideAnchorsContext"

/**
 * True when markdown is truncated to one line. Fenced code must stay inline
 * so it cannot grow into a syntax highlighter or mermaid diagram. Widget
 * labels that are not truncating keep fenced-code rendering unchanged.
 */
const TruncateContext = createContext(false)
TruncateContext.displayName = "TruncateContext"

const CustomHeading: FC<HeadingProps> = ({ node, children, ...rest }) => {
  const anchor = rest["data-anchor"]
  const hideAnchor = useContext(HideAnchorsContext)
  return (
    <HeadingWithActionElements
      tag={node.tagName}
      anchor={anchor}
      hideAnchor={hideAnchor}
      tagProps={rest}
    >
      {children}
    </HeadingWithActionElements>
  )
}
interface RenderedMarkdownProps {
  /**
   * The Markdown formatted text to render.
   */
  source: string

  /**
   * True if HTML is allowed in the source string. If this is false,
   * any HTML will be escaped in the output.
   */
  allowHTML: boolean

  overrideComponents?: Components

  /**
   * Indicates widget labels & restricts allowed elements
   */
  isLabel?: boolean

  /**
   * Does not allow links
   */
  disableLinks?: boolean

  /**
   * Optional help text for inline help tooltips.
   * When present, :help[] markers in the source will use this text.
   */
  helpText?: string

  /**
   * Enables unterminated markdown completion (via remend) during streaming.
   */
  unterminatedParsing?: boolean

  /**
   * When true, headers (h1-h6) keep their `id` for deep linking but the
   * visible anchor link icon is not rendered.
   */
  hideAnchors?: boolean

  /**
   * Truncate to one line. When set with isLabel, fenced code is unwrapped
   * so the element cannot grow into a syntax-highlighted block.
   */
  truncate?: boolean
}

export type CustomCodeTagProps = JSX.IntrinsicElements["code"] &
  ReactMarkdownProps & { inline?: boolean }

/**
 * Renders code tag with highlighting based on requested language.
 * Mermaid code blocks are rendered as diagrams (unless streaming is in progress).
 */
export const CustomCodeTag: FC<CustomCodeTagProps> = ({
  inline = false,
  className,
  children,
  ...props
}) => {
  const match = /language-(\w+)/.exec(className ?? "")
  const isStreaming = useContext(StreamingContext)
  const truncate = useContext(TruncateContext)

  const codeText = String(children ?? "")
    .replace(/^\n/, "")
    .replace(/\n$/, "")

  const language = match?.[1] ?? ""

  // Truncated text stays inline: fenced blocks must not grow into syntax
  // highlighters or mermaid diagrams. Non-truncated labels keep fenced-code
  // highlighting.
  if (inline || truncate) {
    return (
      <StyledInlineCode className={className} {...omit(props, "node")}>
        {children}
      </StyledInlineCode>
    )
  }

  // Handle mermaid code blocks: render as a diagram unless streaming
  // (see StreamingContext for rationale).
  if (language.toLowerCase() === "mermaid" && !isStreaming) {
    return (
      <ErrorBoundary>
        <Suspense
          fallback={
            <StyledSquareSkeleton
              data-testid="stSkeleton"
              aria-hidden="true"
            />
          }
        >
          <MermaidChart source={codeText} />
        </Suspense>
      </ErrorBoundary>
    )
  }

  return (
    <ErrorBoundary>
      <Suspense
        fallback={
          <StyledSquareSkeleton data-testid="stSkeleton" aria-hidden="true" />
        }
      >
        <StreamlitSyntaxHighlighter
          language={language}
          showLineNumbers={false}
        >
          {codeText}
        </StreamlitSyntaxHighlighter>
      </Suspense>
    </ErrorBoundary>
  )
}

/**
 * Renders pre tag with added margin.
 */
export const CustomPreTag: FC<ReactMarkdownProps> = ({ children }) => {
  return (
    <StyledPreWrapper data-testid="stMarkdownPre">{children}</StyledPreWrapper>
  )
}

export const CustomMediaTag: FC<
  JSX.IntrinsicElements["img" | "video" | "audio"] &
    ReactMarkdownProps & { node: Element }
> = ({ node, ...props }) => {
  const crossOrigin = useCrossOriginAttribute(props.src)
  const Tag = node.tagName

  const attributes = {
    ...props,
    crossOrigin,
  }
  return <Tag {...attributes} />
}

const HelpTextContext = createContext<string | undefined>(undefined)
HelpTextContext.displayName = "HelpTextContext"

interface CustomHelpIconProps {
  children?: string
}

/**
 * Custom component to render inline help icons in markdown.
 * Wraps InlineTooltipIcon in an inline-block span for proper inline flow.
 *
 * Gets the help text from HelpTextContext (used by the `help` parameter) if available,
 * or falls back to `children` (for manual :help[content] directive usage).
 *
 * Note: When using the :help[content] directive manually in markdown, be aware of
 * text directive limitations:
 * - Newlines (\n) are not supported - use context via the help parameter instead
 * - Brackets [, ] and other special markdown characters may cause parsing issues
 * - For reliable multiline or complex markdown in tooltips, use the help parameter
 *   which passes content via context and avoids directive label limitations.
 */
const CustomHelpIcon: FC<CustomHelpIconProps> = ({ children }) => {
  // Prefer the help parameter (context); fall back to the directive label
  // when it is unset or empty.
  const contextHelpText = useContext(HelpTextContext)
  const directiveLabel = typeof children === "string" ? children : ""
  const tooltipContent = isNullOrEmptyString(contextHelpText)
    ? directiveLabel
    : contextHelpText

  return (
    <StyledHelpIconWrapper>
      <InlineTooltipIcon content={tooltipContent} />
    </StyledHelpIconWrapper>
  )
}

// These are common renderers that don't depend on props or context
const BASE_RENDERERS = {
  pre: CustomPreTag,
  code: CustomCodeTag,
  h1: CustomHeading,
  h2: CustomHeading,
  h3: CustomHeading,
  h4: CustomHeading,
  h5: CustomHeading,
  h6: CustomHeading,
  img: CustomMediaTag,
  video: CustomMediaTag,
  audio: CustomMediaTag,
  "streamlit-help-icon": CustomHelpIcon,
}

/**
 * Create a color mapping based on the theme.
 * Extracted from RenderedMarkdown to reduce re-calculations.
 */
function createColorMapping(theme: EmotionTheme): Map<string, string> {
  const { red, orange, yellow, green, blue, violet, purple, gray, primary } =
    getMarkdownTextColors(theme)
  const {
    redbg,
    orangebg,
    yellowbg,
    greenbg,
    bluebg,
    violetbg,
    purplebg,
    graybg,
    primarybg,
  }: Record<string, string> = getThemeBackgroundColors(theme)

  return new Map(
    Object.entries({
      red: `color: ${red}`,
      orange: `color: ${orange}`,
      yellow: `color: ${yellow}`,
      blue: `color: ${blue}`,
      green: `color: ${green}`,
      violet: `color: ${violet}`,
      gray: `color: ${gray}`,
      grey: `color: ${gray}`,
      primary: `color: ${primary}`,
      // Gradient from red, orange, yellow, green, blue, violet, purple
      rainbow: `color: transparent; background-clip: text; -webkit-background-clip: text; background-image: linear-gradient(to right,
        ${red}, ${orange}, ${yellow}, ${green}, ${blue}, ${violet}, ${purple});`,
      "red-background": `background-color: ${redbg}`,
      "orange-background": `background-color: ${orangebg}`,
      "yellow-background": `background-color: ${yellowbg}`,
      "blue-background": `background-color: ${bluebg}`,
      "green-background": `background-color: ${greenbg}`,
      "violet-background": `background-color: ${violetbg}`,
      "gray-background": `background-color: ${graybg}`,
      "grey-background": `background-color: ${graybg}`,
      "primary-background": `background-color: ${primarybg}`,
      // Gradient from red, orange, yellow, green, blue, violet, purple
      "rainbow-background": `background: linear-gradient(to right,
        ${redbg}, ${orangebg}, ${yellowbg}, ${greenbg}, ${bluebg}, ${violetbg}, ${purplebg});`,
    })
  )
}

/**
 * Factory function to create the help icon directive plugin
 */
function createRemarkHelpIcon() {
  return () => (tree: MdastRoot) => {
    visit(tree, "textDirective", (node, _index, _parent) => {
      const nodeName = String(node.name)

      // Handle help icon directive (:help[tooltip content])
      if (nodeName === "help") {
        const data = (node.data ??= {})
        data.hName = "streamlit-help-icon"
        data.hProperties ??= {}
        // Pass the children through so CustomHelpIcon can extract the content
        return
      }
    })

    return tree
  }
}

/**
 * Validates that a string is a valid CSS color value.
 * Accepts hex colors (#RGB, #RRGGBB, #RGBA, #RRGGBBAA), rgb(), rgba(), hsl(), hsla(),
 * and named colors.
 *
 * @param color - The color string to validate
 * @returns true if the color is valid, false otherwise
 */
export function isValidCssColor(color: string): boolean {
  if (!color) return false
  try {
    parseToRgba(color)
    return true
  } catch {
    return false
  }
}

/**
 * Factory function to create the color and small text directive plugin
 */
function createRemarkColoringAndSmall(
  theme: EmotionTheme,
  colorMapping: Map<string, string>
) {
  return () => (tree: MdastRoot) => {
    visit(tree, "textDirective", (node, _index, _parent) => {
      const nodeName = String(node.name)

      // Handle shimmer text directive (:shimmer[])
      if (nodeName === "shimmer") {
        const data = (node.data ??= {})
        data.hName = "span"
        data.hProperties ??= {}
        data.hProperties.className = ["stMarkdownShimmer"]
        return
      }

      // Handle small text directive (:small[])
      if (nodeName === "small") {
        const data = (node.data ??= {})
        data.hName = "span"
        data.hProperties ??= {}
        data.hProperties.style = `font-size: ${theme.fontSizes.sm};`
        return
      }

      // Handle custom color directive (:color[text]{foreground="...", background="..."})
      if (nodeName === "color" && node.attributes) {
        const { foreground, background } = node.attributes
        const validForeground = isValidCssColor(foreground ?? "")
        const validBackground = isValidCssColor(background ?? "")

        const data = (node.data ??= {})
        data.hName = "span"
        data.hProperties ??= {}

        if (validForeground || validBackground) {
          const styles: string[] = []

          if (validForeground) {
            styles.push(`color: ${foreground}`)
          }

          if (validBackground) {
            styles.push(`background-color: ${background}`)
          }

          // Use background class when background is set (has more styling: padding, border-radius)
          const className = validBackground
            ? "stMarkdownColoredBackground"
            : "stMarkdownColoredText"

          data.hProperties.style = styles.join("; ")
          data.hProperties.className = [className]
        }
        // When both colors are invalid, render as plain span (no style)
        // to preserve the content text rather than falling through to
        // unsupported directive cleanup which would lose the content
        return
      }

      // Handle badge directives (:color-badge[])
      const badgeMatch = nodeName.match(/^(.+)-badge$/)
      if (badgeMatch && colorMapping.has(badgeMatch[1])) {
        const color = badgeMatch[1]

        // rainbow-badge is not supported because the rainbow text effect uses
        // background-clip: text with a transparent color, which conflicts with
        // having a background color for the badge.
        // We *could* support it by using a nested span structure, but that breaks
        // the material icon handling below.
        // We can support that in the future if we want to, but I think a
        // rainbow-colored badge shouldn't be a common use case anyway.
        if (color === "rainbow") {
          return
        }

        const textColor = colorMapping.get(color)
        const bgColor = colorMapping.get(`${color}-background`)

        if (textColor !== undefined && bgColor !== undefined) {
          const data = (node.data ??= {})
          data.hName = "span"
          data.hProperties ??= {}
          data.hProperties.className = ["stMarkdownBadge"]
          data.hProperties.style = `${bgColor}; ${textColor}; font-size: ${theme.fontSizes.sm};`
          return
        }
      }

      // Handle color directives (:color[] or :color-background[])
      if (colorMapping.has(nodeName)) {
        const data = (node.data ??= {})
        const style = colorMapping.get(nodeName)
        data.hName = "span"
        data.hProperties ??= {}
        data.hProperties.style = style
        // Add class name specific to colored text used for button hover selector
        // to override text color
        data.hProperties.className = ["stMarkdownColoredText"]
        // Add class for background color for custom styling
        if (
          style !== undefined &&
          (/background-color:/.test(style) || /background:/.test(style))
        ) {
          data.hProperties.className = ["stMarkdownColoredBackground"]
        }
        return
      }
    })
    return tree
  }
}

/**
 * Factory function to create the unsupported directives cleanup plugin.
 * This plugin should run last to convert any unsupported text directives
 * to plain text, ensuring they are rendered rather than ignored.
 */
function createRemarkUnsupportedDirectivesCleanup(): () => (
  tree: MdastRoot
) => MdastRoot {
  return () => (tree: MdastRoot) => {
    visit(tree, "textDirective", (node, index, parent) => {
      // Convert unsupported text directives to plain text to avoid them being
      // ignored / not rendered. See https://github.com/streamlit/streamlit/issues/8726,
      // https://github.com/streamlit/streamlit/issues/5968
      // Don't convert if the directive was already handled by another plugin
      if (
        isNullOrEmptyString(node.data?.hName) &&
        parent &&
        index !== undefined
      ) {
        const textNode: Text = {
          type: "text",
          value: `:${node.name}`,
        }
        parent.children[index] = textNode
      }
    })
    return tree
  }
}

/**
 * Factory function to create the material icons directive plugin
 */
function createRemarkMaterialIcons(theme: EmotionTheme) {
  return () => (tree: MdastRoot) => {
    function replace(
      _fullMatch: string,
      iconName: string
    ): MdastInlineHastNode {
      return {
        type: "emphasis",
        children: [],
        data: {
          hName: "span",
          hProperties: {
            role: "img",
            ariaLabel: iconName + " icon",
            // Prevent the icon text from being translated
            // this would break the icon display in the UI.
            // https://github.com/streamlit/streamlit/issues/10168
            translate: "no",
            // We need to use string-style CSS here so that it works
            // correctly with the rehype-raw plugin.
            style: `
            display: inline-block;
            font-family: ${theme.genericFonts.iconFont};
            font-weight: ${theme.fontWeights.normal};
            user-select: none;
            vertical-align: bottom;
            white-space: nowrap;
            word-wrap: normal;
            `,
          },
          hChildren: [{ type: "text", value: iconName }],
        },
      }
    }
    // We replace all `:material/` occurrences with `:material_` to avoid
    // conflicts with the directive plugin.
    // Since all `:material/` already got replaced with `:material_`
    // within the markdown text (see below), we need to use `:material_`
    // within the regex.
    findAndReplace(tree, [
      [
        /:material_(\w+):/g,
        replace as (fullMatch: string, iconName: string) => Emphasis,
      ],
    ])
    return tree
  }
}

/**
 * Factory function to create the streamlit logo plugin
 */
function createRemarkStreamlitLogo() {
  return () => (tree: MdastRoot) => {
    function replaceStreamlit(): MdastInlineHastNode {
      return {
        type: "emphasis",
        children: [],
        data: {
          hName: "img",
          hProperties: {
            src: streamlitLogo,
            alt: "Streamlit logo",
            // We need to use string-style CSS here so that it works
            // correctly with the rehype-raw plugin.
            // The base of the Streamlit logo is curved, so move it down a bit to
            // make it look aligned with the text.
            style: `display: inline-block; user-select: none; height: 0.75em; vertical-align: baseline; margin-bottom: -0.05ex;`,
          },
        },
      }
    }
    findAndReplace(tree, [
      [/:streamlit:/g, replaceStreamlit as () => Emphasis],
    ])
    return tree
  }
}

/**
 * Factory function to create typographical symbols plugin
 */
function createRemarkTypographicalSymbols() {
  return () => (tree: MdastRoot) => {
    visit(tree, (node, _index, parent) => {
      if (
        parent &&
        (parent.type === "link" || parent.type === "linkReference")
      ) {
        // Don't replace symbols in links.
        // Note that remark extensions are not applied in code blocks and latex
        // formulas, so we don't need to worry about them here.
        return
      }

      if (node.type === "text" && node.value) {
        // Only replace symbols wrapped in spaces, so it's a bit safer in case the
        // symbols are used as part of a word or longer string of symbols.
        const replacements = [
          [/(^|\s)<->(\s|$)/g, "$1↔$2"],
          [/(^|\s)->(\s|$)/g, "$1→$2"],
          [/(^|\s)<-(\s|$)/g, "$1←$2"],
          [/(^|\s)--(\s|$)/g, "$1—$2"],
          [/(^|\s)>=(\s|$)/g, "$1≥$2"],
          [/(^|\s)<=(\s|$)/g, "$1≤$2"],
          [/(^|\s)~=(\s|$)/g, "$1≈$2"],
        ]

        let newValue = node.value
        for (const [pattern, replacement] of replacements) {
          newValue = newValue.replace(pattern, replacement as string)
        }

        if (newValue !== node.value) {
          node.value = newValue
        }
      }
    })

    return tree
  }
}

/**
 * Completes unclosed Streamlit directive syntax (e.g., `:red[text`) during streaming.
 *
 * Runs before remend's link handler (priority 10 < 20) to prevent incomplete directives
 * from being misinterpreted as markdown links, which produces "(streamdown:incomplete-link)".
 * See: https://github.com/streamlit/streamlit/issues/14460
 */
const directiveCompletionHandler: RemendHandler = {
  name: "streamlit-directives",
  priority: 10,
  handle: (text: string): string => {
    // Match directive patterns like :red[, :small[, :red-background[
    const directivePattern = /:[a-z][a-z0-9-]*\[/
    const firstMatch = directivePattern.exec(text)
    if (!firstMatch) {
      return text
    }

    // Track directive openings (:<name>[), nested brackets, and close with ']'.
    // We track all '[' inside directives to handle cases like `:red[text [link]`
    // where nested brackets need proper balancing.
    let depth = 1
    let i = firstMatch.index + firstMatch[0].length

    while (i < text.length) {
      const char = text[i]

      if (char === "[" && depth > 0) {
        depth += 1
        i += 1
        continue
      }

      if (char === "]" && depth > 0) {
        depth -= 1
        i += 1
        continue
      }

      if (char === ":") {
        // Attempt to match another directive starting at this position.
        const remainingText = text.slice(i)
        const nextMatch = directivePattern.exec(remainingText)
        if (nextMatch?.index === 0) {
          depth += 1
          i += nextMatch[0].length
          continue
        }
      }

      i += 1
    }

    return depth > 0 ? text + "]".repeat(depth) : text
  },
}

// Options for remend to use the directive completion handler
const REMEND_OPTIONS = { handlers: [directiveCompletionHandler] }

// Standard remark plugins that don't depend on theme or props
// Note: RenderedMarkdown adds remarkMathPlugin and the lazy-loaded remarkEmoji
// only when the source needs them
const BASE_REMARK_PLUGINS = [
  remarkGfm,
  remarkDirective,
  createRemarkHelpIcon(),
  createRemarkStreamlitLogo(),
  createRemarkTypographicalSymbols(),
]

// Sets disallowed markdown for widget labels
const LABEL_DISALLOWED_ELEMENTS = [
  // Restricts table elements, headings, unordered/ordered lists, task lists,
  // horizontal rules, and blockquotes. Images are allowed but have a max height
  // equal to the text height. Fenced `pre` stays allowed so labels keep
  // syntax-highlighted code; truncation unwraps it separately.
  "table",
  "thead",
  "tbody",
  "tr",
  "th",
  "td",
  "h1",
  "h2",
  "h3",
  "h4",
  "h5",
  "h6",
  "ul",
  "ol",
  "li",
  "input",
  "hr",
  "blockquote",
]

// Truncation also unwraps fenced code so wrap=False text stays one line.
const TRUNCATE_DISALLOWED_ELEMENTS = [...LABEL_DISALLOWED_ELEMENTS, "pre"]

// Add link disallowing to the base disallowed elements
const LINKS_DISALLOWED_ELEMENTS = [...LABEL_DISALLOWED_ELEMENTS, "a"]
const TRUNCATE_LINKS_DISALLOWED_ELEMENTS = [
  ...TRUNCATE_DISALLOWED_ELEMENTS,
  "a",
]

interface LinkProps {
  node?: Element
  children?: ReactNode
  href?: string
  title?: string
  target?: string
  rel?: string
}

// Using target="_blank" without rel="noopener noreferrer" is a security risk:
// see https://mathiasbynens.github.io/rel-noopener
export function LinkWithTargetBlank(props: LinkProps): ReactElement {
  // if it's a #hash link, don't open in new tab
  const { href } = props
  if (href?.startsWith("#") === true) {
    const { children, ...rest } = props
    return <a {...omit(rest, "node")}>{children}</a>
  }

  const { title, children, target, rel, ...rest } = props
  return (
    <a
      href={href}
      title={title}
      target={isNullOrEmptyString(target) ? "_blank" : target}
      rel={isNullOrEmptyString(rel) ? "noopener noreferrer" : rel}
      {...omit(rest, "node")}
    >
      {children}
    </a>
  )
}

export const RenderedMarkdown = memo(function RenderedMarkdown({
  allowHTML,
  source,
  overrideComponents,
  isLabel = false,
  disableLinks = false,
  helpText,
  unterminatedParsing = false,
  hideAnchors = false,
  truncate = false,
}: Readonly<RenderedMarkdownProps>): ReactElement {
  const theme = useEmotionTheme()

  const processedSource = useMemo(() => {
    // Replace :material/ with :material_ to avoid conflicts with the directive plugin.
    // The material icon regex in createMaterialIconPlugin uses :material_ to match.
    let processed = source.replaceAll(":material/", ":material_")

    if (isLabel) {
      // Escape markdown syntax that would be stripped in labels, leaving empty content.
      // See: https://github.com/streamlit/streamlit/issues/7359
      //
      // Escapes: "- item", "+ item", "* item", "# heading", "> quote"
      // Does not escape: "not-a-list", "#hashtag", "1.5" (no space after marker)
      //
      // Unordered lists (-, +, *), headings (#), and blockquotes (>)
      // Note: > doesn't need lookahead (always a blockquote), others need (?=\s|$)
      processed = processed.replaceAll(
        /^(\s*)((?:[+\-*]|#+)(?=\s|$)|>)/gm,
        "$1\\$2"
      )
      // Ordered lists (1., 2., etc.): escape only the punctuation, not the digits
      processed = processed.replaceAll(
        /^(\s*)(\d+)([.)])(?=\s|$)/gm,
        "$1$2\\$3"
      )
    }

    // Complete incomplete markdown syntax (e.g., unclosed **bold) during streaming.
    // Only apply when unterminatedParsing is enabled (during streaming).
    // Skip for labels (short, complete strings) and HTML content (may interfere).
    if (unterminatedParsing && !isLabel && !allowHTML) {
      processed = remend(processed, REMEND_OPTIONS)
    }

    return processed
  }, [source, isLabel, allowHTML, unterminatedParsing])

  // Check the source that gets parsed: while streaming, remend closes an
  // unfinished `$$` block so it can render as math right away.
  const needsMath = useMemo(
    () =>
      containsMathSyntax(processedSource, {
        isStreaming: unterminatedParsing,
      }),
    [processedSource, unterminatedParsing]
  )
  const needsEmoji = useMemo(() => containsEmojiShortcodes(source), [source])

  // Lazy load plugins only when needed
  const katexPlugin = useLazyPlugin<KatexPlugin>({
    key: "katex",
    needed: needsMath,
    load: loadKatexPlugin,
    pluginName: "rehype-katex",
  })

  const rawPlugin = useLazyPlugin<RawPlugin>({
    key: "raw",
    needed: allowHTML,
    load: loadRehypeRaw,
    pluginName: "rehype-raw",
  })

  const emojiPlugin = useLazyPlugin<EmojiPlugin>({
    key: "emoji",
    needed: needsEmoji,
    load: loadRemarkEmoji,
    pluginName: "remark-emoji",
  })

  const colorMapping = useMemo(() => createColorMapping(theme), [theme])

  // Wrap plugins once when they load, not on every render or when other deps change
  const wrappedKatexPlugin = useMemo(
    () =>
      isLoadedPlugin(katexPlugin)
        ? wrapRehypePlugin(katexPlugin, "rehype-katex")
        : null,
    [katexPlugin]
  )

  const wrappedRawPlugin = useMemo(
    () =>
      isLoadedPlugin(rawPlugin)
        ? wrapRehypePlugin(rawPlugin, "rehype-raw")
        : null,
    [rawPlugin]
  )

  const wrappedEmojiPlugin = useMemo(
    () =>
      isLoadedPlugin(emojiPlugin)
        ? // Cast needed: unified's Plugin type is more complex than our RemarkPluginFactory wrapper
          wrapRemarkPlugin(emojiPlugin as RemarkPluginFactory, "remark-emoji")
        : null,
    [emojiPlugin]
  )

  const remarkPlugins = useMemo<PluggableList>(() => {
    const plugins: PluggableList = [
      // Parse math only when the source contains a formula, so dollar amounts
      // like "$5 and $10" stay plain text
      ...(needsMath ? [remarkMathPlugin] : []),
      ...BASE_REMARK_PLUGINS,
      createRemarkColoringAndSmall(theme, colorMapping),
      createRemarkMaterialIcons(theme),
    ]

    if (needsEmoji && wrappedEmojiPlugin) {
      plugins.push(wrappedEmojiPlugin)
    }

    // This plugin must run last to clean up any unsupported directives
    plugins.push(createRemarkUnsupportedDirectivesCleanup())

    return plugins
  }, [theme, colorMapping, needsMath, needsEmoji, wrappedEmojiPlugin])

  const rehypePlugins = useMemo<PluggableList>(() => {
    const plugins: PluggableList = []

    if (needsMath && wrappedKatexPlugin) {
      plugins.push(wrappedKatexPlugin)
    }

    if (allowHTML && wrappedRawPlugin) {
      plugins.push(wrappedRawPlugin)
    }

    // This plugin must run last to ensure the inline property is set correctly
    // and not overwritten by other plugins like rehypeRaw
    plugins.push(rehypeSetCodeInlineProperty)

    return plugins
  }, [allowHTML, needsMath, wrappedKatexPlugin, wrappedRawPlugin])

  const renderers = useMemo(
    () =>
      ({
        ...BASE_RENDERERS,
        a: LinkWithTargetBlank,
        ...overrideComponents,
      }) as Components,
    [overrideComponents]
  )

  const disallowed = useMemo(() => {
    if (!isLabel) return []
    if (truncate) {
      return disableLinks
        ? TRUNCATE_LINKS_DISALLOWED_ELEMENTS
        : TRUNCATE_DISALLOWED_ELEMENTS
    }
    return disableLinks ? LINKS_DISALLOWED_ELEMENTS : LABEL_DISALLOWED_ELEMENTS
  }, [isLabel, truncate, disableLinks])

  // Show skeleton while required plugins are still loading
  // A plugin is "loading" if it's needed but state is still null (not loaded, not failed)
  const isLoadingPlugins =
    (needsMath && katexPlugin === null) ||
    (allowHTML && rawPlugin === null) ||
    (needsEmoji && emojiPlugin === null)

  if (isLoadingPlugins) {
    return (
      <ErrorBoundary>
        <StyledSquareSkeleton data-testid="stSkeleton" aria-hidden="true" />
      </ErrorBoundary>
    )
  }

  const markdown = (
    <ReactMarkdown
      remarkPlugins={remarkPlugins}
      rehypePlugins={rehypePlugins}
      components={renderers}
      urlTransform={transformLinkUri}
      disallowedElements={disallowed}
      // unwrap and render children from invalid markdown
      unwrapDisallowed={true}
    >
      {processedSource}
    </ReactMarkdown>
  )

  return (
    <StreamingContext.Provider value={unterminatedParsing}>
      <HelpTextContext.Provider value={helpText}>
        <HideAnchorsContext.Provider value={hideAnchors}>
          <ErrorBoundary>
            {truncate ? (
              <TruncateContext.Provider value={true}>
                {markdown}
              </TruncateContext.Provider>
            ) : (
              markdown
            )}
          </ErrorBoundary>
        </HideAnchorsContext.Provider>
      </HelpTextContext.Provider>
    </StreamingContext.Provider>
  )
})

/**
 * Wraps the <ReactMarkdown> component to include our standard
 * renderers and AST plugins (for syntax highlighting, HTML support, etc).
 */
const StreamlitMarkdown: FC<Props> = ({
  source,
  allowHTML,
  style,
  isCaption = false,
  isLabel,
  boldLabel,
  disableLinks,
  isToast,
  inheritFont,
  inheritLineHeight,
  helpText,
  truncate = false,
  unterminatedParsing,
  hideAnchors,
  isDivider = false,
  dividerGap,
}) => {
  const isInDialog = useContext(IsDialogContext)

  return (
    <StyledStreamlitMarkdown
      isCaption={isCaption}
      isInDialog={isInDialog}
      isLabel={isLabel}
      inheritFont={inheritFont}
      inheritLineHeight={inheritLineHeight}
      boldLabel={boldLabel}
      isToast={isToast}
      truncate={truncate}
      isDivider={isDivider}
      dividerGap={dividerGap}
      style={style}
      className={truncate ? MARKDOWN_ELLIPSIS_CLASS : undefined}
      data-testid={isCaption ? "stCaptionContainer" : "stMarkdownContainer"}
    >
      <RenderedMarkdown
        source={source}
        allowHTML={allowHTML}
        isLabel={isLabel}
        disableLinks={disableLinks}
        helpText={helpText}
        unterminatedParsing={unterminatedParsing}
        hideAnchors={hideAnchors}
        truncate={truncate}
      />
    </StyledStreamlitMarkdown>
  )
}

export default memo(StreamlitMarkdown)
