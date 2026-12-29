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

import type { ReactElement } from "react"

import { cleanup, screen, waitFor, within } from "@testing-library/react"
import type { Element } from "hast"
import ReactMarkdown from "react-markdown"

import IsDialogContext from "~lib/components/core/IsDialogContext"
import IsSidebarContext from "~lib/components/core/IsSidebarContext"
import { mockTheme } from "~lib/mocks/mockTheme"
import { render, renderWithContexts } from "~lib/test_util"
import { getThemeBackgroundColors } from "~lib/theme/getColors"

import StreamlitMarkdown, {
  containsEmojiShortcodes,
  containsMathSyntax,
  createAnchorFromText,
  CustomCodeTag,
  type CustomCodeTagProps,
  CustomMediaTag,
  CustomPreTag,
  HeadingWithActionElements,
  isValidCssColor,
  LinkWithTargetBlank,
} from "./StreamlitMarkdown"
import { StyledStreamlitMarkdown } from "./styled-components"
import { loadKatexPlugin } from "./utils"

// Mock StreamlitConfig using global mock state (see vitest.setup.ts)
vi.mock("@streamlit/utils", async () => {
  const actual = await vi.importActual("@streamlit/utils")
  return {
    ...actual,
    get StreamlitConfig() {
      return globalThis.__mockStreamlitConfig
    },
  }
})

beforeAll(async () => {
  // Load the syntax highlighter before Vitest starts timing the rendering tests.
  await import("~lib/components/elements/CodeBlock/StreamlitSyntaxHighlighter")
}, 30_000)

// Fixture Generator
const getMarkdownElement = (body: string): ReactElement => {
  const components = {
    a: LinkWithTargetBlank,
  }
  return <ReactMarkdown components={components}>{body}</ReactMarkdown>
}

describe("createAnchorFromText", () => {
  it.each([
    // Basic cases
    ["UPPERCASE", "uppercase"],
    ["some header", "some-header"],
    ["some -24$35-9824  header", "some-24-35-9824-header"],
    ["blah___blah___blah", "blah-blah-blah"],

    // Special characters and symbols
    ["header!@#$%^&*()", "header-and"],
    ["  spaces  everywhere  ", "spaces-everywhere"],
    ["multiple---dashes", "multiple-dashes"],
    ["dots...and,commas", "dots-and-commas"],
    ["emoji 👋 test", "emoji-test"],
    ["mixed_case_UPPER", "mixed-case-upper"],

    // Non-English languages and special characters that we can transliterate and slugify
    ["Présentation", "presentation"],
    ["Привет мир", "privet-mir"],
    ["مرحبا بالعالم", "mrhba-balealm"],
    ["Γεια σας κόσμος", "geia-sas-kosmos"],

    // Languages we are not able to slugify - fallback to hash
    ["안녕하세요", "c40769b7"],
    ["こんにちは世界", "f73d32df"],

    // Empty string
    ["", ""],

    // Edge cases that fallback to hash
    [" ", "aa76e70b"],
    ["###", "3ec1ca7"],
    ["---", "6110bfd"],
    ["___", "647ce586"],
  ])("converts '%s' to '%s'", (input, expected) => {
    expect(createAnchorFromText(input)).toEqual(expected)
  })
})

describe("containsMathSyntax", () => {
  it.each([
    // Valid math syntax - should return true
    { input: "$x + y$", expected: true, description: "simple inline math" },
    {
      input: "$\\frac{1}{2}$",
      expected: true,
      description: "inline math with fraction",
    },
    { input: "$$x + y$$", expected: true, description: "display math" },
    {
      input: "$$\nax^2 + bx + c = 0\n$$",
      expected: true,
      description: "multiline display math",
    },
    {
      input: "text $x$ and $y$ more text",
      expected: true,
      description: "multiple inline math",
    },
    {
      input: "$x^2$",
      expected: true,
      description: "inline math with superscript",
    },
    {
      input: "$\\alpha + \\beta$",
      expected: true,
      description: "inline math with Greek letters",
    },
    {
      input: "the $n$-th term",
      expected: true,
      description: "inline math attached to a word",
    },
    {
      input: "1.5$\\times$10$^6$",
      expected: true,
      description: "formulas around a number",
    },
    {
      input: "costs $5 where $x$ is the rate",
      expected: true,
      description: "a formula next to an unescaped dollar amount",
    },
    {
      input: "$$\n\n$$",
      expected: true,
      description: "empty display math from st.latex",
    },
    {
      input: "Type ``` to open a fence. $x^2$",
      expected: true,
      description: "a formula after backticks in the middle of a line",
    },
    {
      input: "Price: \\$$p$",
      expected: true,
      description: "a formula right after an escaped dollar sign",
    },
    {
      input: "\\\\$x$",
      expected: true,
      description: "a formula after an escaped backslash",
    },
    {
      input: "$x \\\\$",
      expected: true,
      description: "inline math ending in a LaTeX line break",
    },
    {
      input: "$$a \\\\$$",
      expected: true,
      description: "display math ending in a LaTeX line break",
    },
    {
      input: "$$$\nx\n$$$",
      expected: true,
      description: "display math with a longer fence",
    },
    {
      input: "\\`$x$\\`",
      expected: true,
      description: "a formula between escaped backticks",
    },
    {
      input: "    ```\n$x$",
      expected: true,
      description: "a formula after an indented code block",
    },

    // Invalid math syntax - should return false (avoid false positives)
    {
      input: "$315K of $1.46M quota",
      expected: false,
      description: "dollar amounts with suffixes",
    },
    {
      input: "$5-$10",
      expected: false,
      description: "dollar range with a hyphen",
    },
    {
      input: "$5/$10",
      expected: false,
      description: "dollar amounts separated by a slash",
    },
    {
      input: "US$5 and US$10",
      expected: false,
      description: "prefixed dollar amounts",
    },
    {
      input: "$x$1",
      expected: false,
      description: "closing $ followed by a digit",
    },
    {
      input: "\\$x\\$",
      expected: false,
      description: "escaped dollar signs",
    },
    {
      input: "`$x$` and $5 and $10",
      expected: false,
      description: "dollar signs in inline code",
    },
    {
      input: "```bash\necho $HOME/$USER\n```\n$5 and $10",
      expected: false,
      description: "dollar signs in a fenced code block",
    },
    {
      input: "```\n$x$",
      expected: false,
      description: "dollar signs in an unclosed fenced code block",
    },
    {
      input: "``$x$`` and $5 and $10",
      expected: false,
      description: "dollar signs in double-backtick inline code",
    },
    {
      input: "`C:\\` costs $5 and `$x$`",
      expected: false,
      description: "a backslash at the end of inline code",
    },
    { input: "$$$$", expected: false, description: "price tier symbols" },
    {
      input: "the price is between $5 and $10",
      expected: false,
      description: "dollar amounts with spaces",
    },
    {
      input: "$ 5 + 10 $",
      expected: false,
      description: "spaces after opening and before closing $",
    },
    {
      input: "$ x + y$",
      expected: false,
      description: "space after opening $",
    },
    {
      input: "$x + y $",
      expected: false,
      description: "space before closing $",
    },
    {
      input: "no math here",
      expected: false,
      description: "no dollar signs",
    },
    { input: "$", expected: false, description: "single dollar sign" },
    {
      input: "just text with $",
      expected: false,
      description: "unclosed dollar sign",
    },
  ])(
    "detects $description correctly",
    ({ input, expected }: { input: string; expected: boolean }) => {
      expect(containsMathSyntax(input)).toBe(expected)
    }
  )

  it.each([
    { input: "$5-$", description: "a dollar range cut off" },
    { input: "US$5 and US$", description: "prefixed amounts cut off" },
    {
      input: "**Price: $5-$**",
      description: "a dollar range in bold that remend closed",
    },
    {
      input: "[Price $5-$](streamdown:incomplete-link)",
      description: "a dollar range in a link that remend closed",
    },
    { input: "Range $5-$▌", description: "a dollar range before a cursor" },
    {
      input: "Plans: $10/mo, $15-$",
      description: "a dollar range after another amount",
    },
  ])(
    "holds back a possible dollar amount while streaming: $description",
    ({ input }: { input: string }) => {
      expect(containsMathSyntax(input, { isStreaming: true })).toBe(false)
      expect(containsMathSyntax(input)).toBe(true)
    }
  )

  it.each([
    { input: "Energy: $E=mc^2$", description: "a formula at the end" },
    { input: "**Area: $x^2$**", description: "a formula in bold" },
    {
      input: "Result: **$2^n$**",
      description: "a formula in bold that starts with a digit",
    },
    { input: "$10^6$▌", description: "a formula before a cursor" },
    { input: "$5-$\nnext", description: "a span on a finished line" },
  ])(
    "detects math while streaming: $description",
    ({ input }: { input: string }) => {
      expect(containsMathSyntax(input, { isStreaming: true })).toBe(true)
    }
  )
})

describe("containsEmojiShortcodes", () => {
  it.each([
    // Valid emoji shortcodes - should return true
    { input: ":smile:", expected: true, description: "basic emoji shortcode" },
    { input: ":+1:", expected: true, description: "thumbs up emoji" },
    { input: ":-1:", expected: true, description: "thumbs down emoji" },
    {
      input: ":joy:",
      expected: true,
      description: "emoji with word characters",
    },
    {
      input: ":face_with_tears_of_joy:",
      expected: true,
      description: "emoji with underscores",
    },
    {
      input: ":custom-emoji:",
      expected: true,
      description: "emoji with hyphens",
    },
    {
      input: ":emoji_name-123:",
      expected: true,
      description: "emoji with underscores, hyphens, and numbers",
    },
    {
      input: "text :smile: more text",
      expected: true,
      description: "emoji within text",
    },
    {
      input: ":smile: :joy:",
      expected: true,
      description: "multiple emojis",
    },
    // Numbers
    { input: ":100:", expected: true, description: "numbers only" },
    { input: ":1234:", expected: true, description: "multi-digit numbers" },
    {
      input: ":2nd_place_medal:",
      expected: true,
      description: "starts with number (2nd)",
    },
    // Hyphens in various positions
    { input: ":e-mail:", expected: true, description: "hyphen in middle" },
    { input: ":t-rex:", expected: true, description: "hyphen after letter" },
    {
      input: ":non-potable_water:",
      expected: true,
      description: "hyphen and underscore",
    },
    {
      input: ":8ball:",
      expected: true,
      description: "starts with digit followed by letters",
    },
    // Clock emojis
    { input: ":clock1:", expected: true, description: "clock emoji" },
    {
      input: ":clock12:",
      expected: true,
      description: "clock emoji double digit",
    },
    {
      input: ":clock1030:",
      expected: true,
      description: "clock emoji with minutes",
    },
    // Country codes and special formats
    { input: ":cn:", expected: true, description: "short country code" },
    { input: ":uk:", expected: true, description: "country code uk" },
    { input: ":us:", expected: true, description: "country code us" },
    // More complex patterns from the actual emoji list
    {
      input: ":slightly_smiling_face:",
      expected: true,
      description: "long underscore name",
    },
    {
      input: ":woman_health_worker:",
      expected: true,
      description: "multiple underscores",
    },
    {
      input: ":+1: and :-1:",
      expected: true,
      description: "both special chars",
    },

    // Invalid shortcodes - should return false
    {
      input: ":material/search:",
      expected: false,
      description: "material icon (excluded)",
    },
    {
      input: ":streamlit:",
      expected: false,
      description: "streamlit logo (excluded)",
    },
    {
      input: "no emoji here",
      expected: false,
      description: "no colons",
    },
    { input: ":", expected: false, description: "single colon" },
    {
      input: ":unclosed",
      expected: false,
      description: "unclosed shortcode",
    },
    {
      input: "text with : colons",
      expected: false,
      description: "colons without emoji pattern",
    },
  ])(
    "detects $description correctly",
    ({ input, expected }: { input: string; expected: boolean }) => {
      expect(containsEmojiShortcodes(input)).toBe(expected)
    }
  )
})

describe("isValidCssColor", () => {
  it.each([
    // Hex colors - should return true
    { input: "#000", expected: true, description: "3-digit hex" },
    { input: "#FFF", expected: true, description: "3-digit hex uppercase" },
    { input: "#abc", expected: true, description: "3-digit hex lowercase" },
    { input: "#000000", expected: true, description: "6-digit hex" },
    { input: "#FFFFFF", expected: true, description: "6-digit hex uppercase" },
    { input: "#ff5733", expected: true, description: "6-digit hex lowercase" },
    { input: "#0000", expected: true, description: "4-digit hex with alpha" },
    {
      input: "#00000000",
      expected: true,
      description: "8-digit hex with alpha",
    },

    // rgb/rgba - should return true
    { input: "rgb(0, 0, 0)", expected: true, description: "rgb black" },
    { input: "rgb(255, 255, 255)", expected: true, description: "rgb white" },
    {
      input: "rgba(0, 0, 0, 0.5)",
      expected: true,
      description: "rgba with alpha",
    },
    {
      input: "rgba(255, 255, 255, 1)",
      expected: true,
      description: "rgba full alpha",
    },

    // hsl/hsla - should return true
    { input: "hsl(0, 0%, 0%)", expected: true, description: "hsl black" },
    { input: "hsl(360, 100%, 50%)", expected: true, description: "hsl red" },
    {
      input: "hsla(0, 0%, 0%, 0.5)",
      expected: true,
      description: "hsla with alpha",
    },

    // Named colors - should return true
    { input: "red", expected: true, description: "named color red" },
    { input: "blue", expected: true, description: "named color blue" },
    { input: "transparent", expected: true, description: "transparent" },

    // Invalid colors - should return false
    { input: "#", expected: false, description: "hash only" },
    { input: "#12", expected: false, description: "2-digit hex (invalid)" },
    { input: "#12345", expected: false, description: "5-digit hex (invalid)" },
    {
      input: "#1234567",
      expected: false,
      description: "7-digit hex (invalid)",
    },
    {
      input: "#GGGGGG",
      expected: false,
      description: "invalid hex characters",
    },
    { input: "notacolor", expected: false, description: "random string" },
    { input: "rgb()", expected: false, description: "empty rgb" },
    { input: "", expected: false, description: "empty string" },
    {
      input: "javascript:alert(1)",
      expected: false,
      description: "potential XSS",
    },
    {
      input: "expression(alert(1))",
      expected: false,
      description: "CSS expression",
    },
  ])("validates $description correctly", ({ input, expected }) => {
    expect(isValidCssColor(input)).toBe(expected)
  })
})

describe("linkReference", () => {
  it("renders a link with _blank target", () => {
    const body = "Some random URL like [Streamlit](https://streamlit.io/)"
    render(getMarkdownElement(body))
    expect(screen.getByText("Streamlit")).toHaveAttribute(
      "href",
      "https://streamlit.io/"
    )
    expect(screen.getByText("Streamlit")).toHaveAttribute("target", "_blank")
  })

  it("treats a blank target and rel as unset", () => {
    render(
      <LinkWithTargetBlank href="https://example.com" target="" rel="">
        Example
      </LinkWithTargetBlank>
    )

    const link = screen.getByRole("link", { name: "Example" })
    expect(link).toHaveAttribute("target", "_blank")
    expect(link).toHaveAttribute("rel", "noopener noreferrer")
  })

  it("renders a link without title", () => {
    const body =
      "Everybody loves [The Internet Archive](https://archive.org/)."
    render(getMarkdownElement(body))
    const link = screen.getByText("The Internet Archive")
    expect(link).toHaveAttribute("href", "https://archive.org/")
    expect(link).not.toHaveAttribute("title")
  })

  it("renders a link containing a title", () => {
    const body =
      "My favorite search engine is " +
      '[Duck Duck Go](https://duckduckgo.com/ "The best search engine for privacy").'
    render(getMarkdownElement(body))
    const link = screen.getByText("Duck Duck Go")
    expect(link).toHaveAttribute("href", "https://duckduckgo.com/")
    expect(link).toHaveAttribute("title", "The best search engine for privacy")
  })

  it("renders a link containing parentheses", () => {
    const body =
      "Here's a link containing parentheses [Yikes](http://msdn.microsoft.com/en-us/library/aa752574(VS.85).aspx)"
    render(getMarkdownElement(body))
    const link = screen.getByText("Yikes")
    expect(link instanceof HTMLAnchorElement).toBe(true)
    expect(link).toHaveAttribute(
      "href",
      "http://msdn.microsoft.com/en-us/library/aa752574(VS.85).aspx"
    )
  })

  it("does not render a link if only [text] and no (href)", () => {
    const body = "Don't convert to a link if only [text] and missing (href)"
    render(getMarkdownElement(body))
    const element = screen.getByText("text", { exact: false })
    expect(element).toHaveTextContent(
      "Don't convert to a link if only [text] and missing (href)"
    )
    expect(element instanceof HTMLAnchorElement).toBe(false)
  })
})

describe("link URL scheme security", () => {
  it.each([
    "javascript:alert(document.domain)",
    "JavaScript:alert(1)", // case-insensitive
    "  javascript:alert(1)", // leading whitespace
    "javascript:alert(1)  ", // trailing whitespace
    "vbscript:msgbox(1)",
    "VBScript:execute()", // case-insensitive
  ])("blocks dangerous URL: %s", url => {
    render(
      <StreamlitMarkdown source={`[Click me](${url})`} allowHTML={false} />
    )
    // Returns "#" to prevent navigation (empty href with target="_blank"
    // would open current page in new tab)
    const link = screen.getByText("Click me")
    expect(link).toHaveAttribute("href", "#")
    // Verify blocked links don't open in new tab (LinkWithTargetBlank returns
    // target="_self" for URLs starting with "#")
    expect(link).not.toHaveAttribute("target", "_blank")
  })

  // Raw HTML links go through rehype-raw and reach transformLinkUri.
  // Test C0 control characters and internal whitespace bypasses in this context.
  // The markdown parser already sanitizes these for standard [text](url) links,
  // but raw HTML needs explicit protection.
  // Note: Some C0 control characters (like SOH \x01) are converted to Unicode
  // replacement characters by rehype-raw before reaching transformLinkUri.
  // This is safe because browsers don't strip replacement characters from URLs.
  it.each([
    '<a href="javascript:alert(1)">link</a>',
    '<a href="vbscript:alert(1)">link</a>',
    '<a href="JAVASCRIPT:alert(1)">link</a>', // case-insensitive
    '<a href="  javascript:alert(1)">link</a>', // leading whitespace
    // HTML entity-encoded bypass attempts (internal tabs/newlines)
    // These become actual C0 control characters when parsed by the browser
    '<a href="java&#9;script:alert(1)">link</a>', // tab via HTML entity
    '<a href="java&#10;script:alert(1)">link</a>', // newline via HTML entity
    '<a href="java&#13;script:alert(1)">link</a>', // CR via HTML entity
  ])("blocks dangerous raw HTML URLs: %s", async source => {
    render(<StreamlitMarkdown source={source} allowHTML={true} />)
    const link = await screen.findByText("link")
    expect(link).toHaveAttribute("href", "#")
    // Verify blocked links don't open in new tab
    expect(link).not.toHaveAttribute("target", "_blank")
  })

  it.each([
    "https://example.com",
    "http://example.com",
    "mailto:test@example.com",
    "tel:+1234567890",
    "data:image/png;base64,abc123",
    "data:text/plain,hello",
    "/relative/path",
    "#anchor",
  ])("allows safe URL: %s", url => {
    render(
      <StreamlitMarkdown source={`[Click me](${url})`} allowHTML={false} />
    )
    expect(screen.getByText("Click me")).toHaveAttribute("href", url)
  })
})

describe("StreamlitMarkdown", () => {
  let bgColors: ReturnType<typeof getThemeBackgroundColors>
  let backgroundColorMapping: Map<string, string>

  beforeAll(async () => {
    // Use the actual implementation to get background colors
    bgColors = getThemeBackgroundColors(mockTheme.emotion)

    backgroundColorMapping = new Map([
      ["red", bgColors.redbg],
      ["orange", bgColors.orangebg],
      ["yellow", bgColors.yellowbg],
      ["blue", bgColors.bluebg],
      ["green", bgColors.greenbg],
      ["violet", bgColors.violetbg],
      ["gray", bgColors.graybg],
      ["grey", bgColors.graybg],
    ])

    // Warm the KaTeX imports so module transformation does not use the
    // rendering tests' time limit.
    await loadKatexPlugin()
  })

  it("renders header anchors when isInSidebar is false", () => {
    const source = "# header"
    render(
      <IsSidebarContext.Provider value={false}>
        <StreamlitMarkdown source={source} allowHTML={false} />
      </IsSidebarContext.Provider>
    )
    expect(
      screen.getByTestId("stHeadingWithActionElements")
    ).toBeInTheDocument()
  })

  it("renders header anchors when isInDialog is false", () => {
    const source = "# header"
    render(
      <IsDialogContext.Provider value={false}>
        <StreamlitMarkdown source={source} allowHTML={false} />
      </IsDialogContext.Provider>
    )
    expect(
      screen.getByTestId("stHeadingWithActionElements")
    ).toBeInTheDocument()
  })

  it("passes props properly", async () => {
    const source =
      "<a class='nav_item' href='//0.0.0.0:8501/?p=some_page' target='_self'>Some Page</a>"
    render(<StreamlitMarkdown source={source} allowHTML={true} />)
    const link = await screen.findByText("Some Page")
    expect(link).toHaveAttribute("href", "//0.0.0.0:8501/?p=some_page")
    expect(link).toHaveAttribute("target", "_self")
  })

  it("doesn't render header anchors when isInSidebar is true", () => {
    const source = "# header"
    render(
      <IsSidebarContext.Provider value={true}>
        <StreamlitMarkdown source={source} allowHTML={false} />
      </IsSidebarContext.Provider>
    )
    expect(
      screen.queryByTestId("stHeadingWithActionElements")
    ).not.toBeInTheDocument()
  })

  it("doesn't render header anchors when isInDialog is true", () => {
    const source = "# header"
    render(
      <IsDialogContext.Provider value={true}>
        <StreamlitMarkdown source={source} allowHTML={false} />
      </IsDialogContext.Provider>
    )
    expect(
      screen.queryByTestId("stHeadingWithActionElements")
    ).not.toBeInTheDocument()
  })

  it("uses aria-labelledby when help is present in the sidebar (no anchor id)", () => {
    render(
      <IsSidebarContext.Provider value={true}>
        <IsDialogContext.Provider value={false}>
          <HeadingWithActionElements tag="h2" help="Help text">
            Hello
          </HeadingWithActionElements>
        </IsDialogContext.Provider>
      </IsSidebarContext.Provider>
    )

    const heading = screen.getByRole("heading", { name: "Hello" })
    expect(heading).toHaveAttribute("aria-labelledby")
    expect(heading).not.toHaveAttribute("id")

    const labelId = heading.getAttribute("aria-labelledby")
    expect(labelId).toBeTruthy()
    expect(within(heading).getByText("Hello")).toHaveAttribute("id", labelId)
  })

  it("uses aria-labelledby when the anchor icon is present (non-sidebar)", () => {
    render(
      <IsSidebarContext.Provider value={false}>
        <IsDialogContext.Provider value={false}>
          <HeadingWithActionElements tag="h2" anchor="my-anchor">
            Hello
          </HeadingWithActionElements>
        </IsDialogContext.Provider>
      </IsSidebarContext.Provider>
    )

    const heading = screen.getByRole("heading", { name: "Hello" })
    expect(heading).toHaveAttribute("id", "my-anchor")
    expect(heading).toHaveAttribute("aria-labelledby")

    const labelId = heading.getAttribute("aria-labelledby")
    expect(labelId).toBeTruthy()
    expect(within(heading).getByText("Hello")).toHaveAttribute("id", labelId)
  })

  it("does not use aria-labelledby when no action elements are present", () => {
    render(
      <IsSidebarContext.Provider value={false}>
        <IsDialogContext.Provider value={false}>
          <HeadingWithActionElements tag="h2" anchor="my-anchor" hideAnchor>
            Hello
          </HeadingWithActionElements>
        </IsDialogContext.Provider>
      </IsSidebarContext.Provider>
    )

    const heading = screen.getByRole("heading", { name: "Hello" })
    expect(heading).toHaveAttribute("id", "my-anchor")
    expect(heading).not.toHaveAttribute("aria-labelledby")
  })

  it("treats a blank anchor as unset and generates one from the heading text", () => {
    render(
      <IsSidebarContext.Provider value={false}>
        <IsDialogContext.Provider value={false}>
          <HeadingWithActionElements tag="h2" anchor="">
            Hello World
          </HeadingWithActionElements>
        </IsDialogContext.Provider>
      </IsSidebarContext.Provider>
    )

    expect(screen.getByRole("heading")).toHaveAttribute("id", "hello-world")
  })

  it("hides the anchor in the sidebar when hideAnchor is false", () => {
    render(
      <IsSidebarContext.Provider value={true}>
        <IsDialogContext.Provider value={false}>
          <HeadingWithActionElements
            tag="h2"
            anchor="my-anchor"
            hideAnchor={false}
          >
            Hello
          </HeadingWithActionElements>
        </IsDialogContext.Provider>
      </IsSidebarContext.Provider>
    )

    expect(
      screen.queryByRole("link", { name: "Link to heading" })
    ).not.toBeInTheDocument()
  })

  it("updates heading anchor when text changes across reruns (no explicit anchor)", () => {
    const { rerender } = render(
      <IsSidebarContext.Provider value={false}>
        <IsDialogContext.Provider value={false}>
          <HeadingWithActionElements tag="h2">
            First Heading
          </HeadingWithActionElements>
        </IsDialogContext.Provider>
      </IsSidebarContext.Provider>
    )

    const heading = screen.getByRole("heading")
    expect(heading).toHaveAttribute("id", "first-heading")

    rerender(
      <IsSidebarContext.Provider value={false}>
        <IsDialogContext.Provider value={false}>
          <HeadingWithActionElements tag="h2">
            Second Heading
          </HeadingWithActionElements>
        </IsDialogContext.Provider>
      </IsSidebarContext.Provider>
    )

    // useLayoutEffect commits the re-derived id before paint, so the assertion
    // can be direct -- no waitFor needed.
    expect(screen.getByRole("heading")).toHaveAttribute("id", "second-heading")
    // #8793 was reported through the anchor link, so assert its href too.
    expect(
      screen.getByRole("link", { name: "Link to heading" })
    ).toHaveAttribute("href", "#second-heading")
    // The stale anchor must be gone, not merely joined by the new one.
    expect(screen.getByRole("heading")).not.toHaveAttribute(
      "id",
      "first-heading"
    )
  })

  it("keeps an explicit anchor when heading text changes across reruns", () => {
    const { rerender } = render(
      <IsSidebarContext.Provider value={false}>
        <IsDialogContext.Provider value={false}>
          <HeadingWithActionElements tag="h2" anchor="my-anchor">
            First Heading
          </HeadingWithActionElements>
        </IsDialogContext.Provider>
      </IsSidebarContext.Provider>
    )

    expect(screen.getByRole("heading")).toHaveAttribute("id", "my-anchor")

    rerender(
      <IsSidebarContext.Provider value={false}>
        <IsDialogContext.Provider value={false}>
          <HeadingWithActionElements tag="h2" anchor="my-anchor">
            Second Heading
          </HeadingWithActionElements>
        </IsDialogContext.Provider>
      </IsSidebarContext.Provider>
    )

    // A developer-supplied anchor is never re-derived from the text.
    expect(screen.getByRole("heading")).toHaveTextContent("Second Heading")
    expect(screen.getByRole("heading")).toHaveAttribute("id", "my-anchor")
  })

  it("propagates header attributes to custom header", async () => {
    const source = '<h1 data-test="lol">alsdkjhflaf</h1>'
    render(<StreamlitMarkdown source={source} allowHTML />)
    const h1 = await screen.findByRole("heading")
    expect(h1).toHaveAttribute("data-test", "lol")
  })

  it("displays captions correctly", () => {
    const source = "hello this is a caption"
    render(<StreamlitMarkdown allowHTML={false} source={source} isCaption />)
    const caption = screen.getByTestId("stCaptionContainer")
    expect(caption).toHaveTextContent("hello this is a caption")
  })

  // Valid Markdown - italics, bold, strikethrough, code, links, emojis, shortcodes
  const validCases = [
    { input: "*Italicized Text*", tag: "em", expected: "Italicized Text" },
    { input: "**Bold Text**", tag: "strong", expected: "Bold Text" },
    {
      input: "~Strikethough Text~",
      tag: "del",
      expected: "Strikethough Text",
    },
    { input: "`Code Block`", tag: "code", expected: "Code Block" },
    { input: "[Link Text](www.example.com)", tag: "a", expected: "Link Text" },
    { input: "🐶", tag: "p", expected: "🐶" },
    { input: ":joy:", tag: "p", expected: "😂" },
    { input: ":material/search:", tag: "span", expected: "search" },
  ]

  it.each(validCases)(
    "renders valid markdown when isLabel is true - $tag",
    async ({ input, tag, expected }) => {
      render(<StreamlitMarkdown source={input} allowHTML={false} isLabel />)
      // Use findByText for emoji shortcodes since remark-emoji is lazy-loaded
      const markdownText =
        input === ":joy:"
          ? await screen.findByText(expected)
          : screen.getByText(expected)
      expect(markdownText).toBeInTheDocument()

      const expectedTag = markdownText.nodeName.toLowerCase()
      expect(expectedTag).toEqual(tag)

      // Removes rendered StreamlitMarkdown component before next case run
      cleanup()
    }
  )

  it("renders streamlit logo in markdown when isLabel is true", () => {
    render(
      <StreamlitMarkdown source={":streamlit:"} allowHTML={false} isLabel />
    )
    const image = screen.getByRole("img")
    expect(image).toHaveAttribute("alt", "Streamlit logo")
  })

  it("renders streamlit logo with allowHTML=true", async () => {
    render(<StreamlitMarkdown source={":streamlit:"} allowHTML={true} />)
    const image = await screen.findByRole("img")
    expect(image).toHaveAttribute("alt", "Streamlit logo")
    expect(image).toHaveStyle("display: inline-block")
    expect(image).toHaveStyle("user-select: none")
  })

  it("keeps adjacent text when rendering a streamlit logo", () => {
    render(
      <StreamlitMarkdown
        source={":streamlit: Rocks"}
        allowHTML={false}
        isLabel
      />
    )
    const image = screen.getByRole("img", { name: "Streamlit logo" })
    expect(image.tagName.toLowerCase()).toBe("img")
    expect(image).not.toHaveTextContent("Rocks")
    expect(image.parentElement).toHaveTextContent("Rocks")
  })

  it("renders material icons with allowHTML=true", async () => {
    const source = `:material/search: Icon`
    render(<StreamlitMarkdown source={source} allowHTML={true} />)
    const markdown = await screen.findByText("search")
    const tagName = markdown.nodeName.toLowerCase()
    expect(tagName).toBe("span")
    expect(markdown).toHaveStyle("font-family: Material Symbols Rounded")
    expect(markdown).not.toHaveTextContent("Icon")
    expect(markdown.parentElement).toHaveTextContent("Icon")
  })

  // Typographical symbol replacements
  const symbolReplacementCases = [
    { input: "a -> b", tag: "p", expected: "a → b" },
    { input: "a <- b", tag: "p", expected: "a ← b" },
    { input: "a <-> b", tag: "p", expected: "a ↔ b" },
    { input: "a -- b", tag: "p", expected: "a — b" },
    { input: "a >= b", tag: "p", expected: "a ≥ b" },
    { input: "a <= b", tag: "p", expected: "a ≤ b" },
    { input: "a ~= b", tag: "p", expected: "a ≈ b" },
    {
      input: "[Link ->](https://example.com/arrow->)",
      tag: "a",
      expected: "Link ->",
    },
    { input: "`Code ->`", tag: "code", expected: "Code ->" },
  ]

  it.each(symbolReplacementCases)(
    "replaces symbols with nicer typographical symbols - $input",
    ({ input, tag, expected }) => {
      render(<StreamlitMarkdown source={input} allowHTML={false} isLabel />)
      const markdownText = screen.getByText(expected)
      expect(markdownText).toBeInTheDocument()

      const expectedTag = markdownText.nodeName.toLowerCase()
      expect(expectedTag).toEqual(tag)

      // Removes rendered StreamlitMarkdown component before next case run
      cleanup()
    }
  )

  // Invalid Markdown - images, table elements, headings, unordered/ordered lists, task lists, horizontal rules, & blockquotes
  const table = `| Syntax | Description |
  | ----------- | ----------- |
  | Header      | Title       |
  | Paragraph   | Text        |`
  const tableText = "Syntax Description Header Title Paragraph Text"
  const horizontalRule = `

  ---

  Horizontal rule
  `

  const invalidCases = [
    { input: table, tag: "table", expected: tableText },
    { input: table, tag: "thead", expected: tableText },
    { input: table, tag: "tbody", expected: tableText },
    { input: table, tag: "tr", expected: tableText },
    { input: table, tag: "th", expected: tableText },
    { input: table, tag: "td", expected: tableText },
    // Markdown syntax is escaped in labels to preserve as text
    // (see https://github.com/streamlit/streamlit/issues/7359)
    { input: "# Heading 1", tag: "h1", expected: "# Heading 1" },
    { input: "## Heading 2", tag: "h2", expected: "## Heading 2" },
    { input: "### Heading 3", tag: "h3", expected: "### Heading 3" },
    { input: "#### Heading 4", tag: "h4", expected: "#### Heading 4" },
    { input: "##### Heading 5", tag: "h5", expected: "##### Heading 5" },
    { input: "###### Heading 6", tag: "h6", expected: "###### Heading 6" },
    { input: "- List Item 1", tag: "ul", expected: "- List Item 1" },
    { input: "- List Item 1", tag: "li", expected: "- List Item 1" },
    { input: "1. List Item 1", tag: "ol", expected: "1. List Item 1" },
    { input: "1. List Item 1", tag: "li", expected: "1. List Item 1" },
    {
      input: "- [ ] Task List Item 1",
      tag: "input",
      expected: "- [ ] Task List Item 1",
    },
    { input: horizontalRule, tag: "hr", expected: "Horizontal rule" },
    { input: "> Blockquote", tag: "blockquote", expected: "> Blockquote" },
  ]

  it.each(invalidCases)(
    "does NOT render invalid markdown when isLabel is true - $tag",
    ({ input, tag, expected }) => {
      render(<StreamlitMarkdown source={input} allowHTML={false} isLabel />)
      const markdownText = screen.getByText(expected)
      expect(markdownText).toBeInTheDocument()

      const expectedTag = markdownText.nodeName.toLowerCase()
      expect(expectedTag).not.toEqual(tag)

      // Removes rendered StreamlitMarkdown component before next case run
      cleanup()
    }
  )

  it("does not render fenced code blocks when truncating a label", () => {
    render(
      <StreamlitMarkdown
        source={"```\nfenced code\n```"}
        allowHTML={false}
        isLabel
        truncate
      />
    )
    expect(screen.queryByTestId("stMarkdownPre")).not.toBeInTheDocument()
    expect(screen.getByText(/fenced code/)).toBeInTheDocument()
  })

  it("keeps fenced code blocks in non-truncated labels", async () => {
    render(
      <StreamlitMarkdown
        source={"```\nfenced code\n```"}
        allowHTML={false}
        isLabel
      />
    )
    expect(await screen.findByTestId("stMarkdownPre")).toBeVisible()
    expect(await screen.findByTestId("stCode")).toBeVisible()
  })

  it("keeps truncated label markdown on one line when the source has blocks", () => {
    const source = [
      "# Heading",
      "",
      "- item",
      "",
      "| a | b |",
      "| - | - |",
      "| 1 | 2 |",
      "",
      "```",
      "code block",
      "```",
    ].join("\n")
    render(
      <StreamlitMarkdown source={source} allowHTML={false} isLabel truncate />
    )
    const container = screen.getByTestId("stMarkdownContainer")
    expect(screen.queryByTestId("stMarkdownPre")).not.toBeInTheDocument()
    expect(screen.queryByRole("heading")).not.toBeInTheDocument()
    expect(screen.queryByRole("table")).not.toBeInTheDocument()
    expect(screen.queryByRole("list")).not.toBeInTheDocument()
    expect(container).toHaveStyle("white-space: nowrap")
    expect(container).toHaveTextContent(/code block/)
  })

  it("inlines leftover paragraphs when truncating", () => {
    render(
      <StreamlitMarkdown
        source={"one\n\ntwo"}
        allowHTML={false}
        isLabel
        truncate
      />
    )
    const container = screen.getByTestId("stMarkdownContainer")
    const paragraphs = container.querySelectorAll("p")
    expect(paragraphs.length).toBeGreaterThan(0)
    for (const paragraph of paragraphs) {
      expect(paragraph).toHaveStyle("display: inline")
    }
    expect(screen.queryByRole("table")).not.toBeInTheDocument()
  })

  it("replaces hard breaks with a gap when truncating", () => {
    render(
      <StreamlitMarkdown source={"one  \ntwo"} allowHTML={false} truncate />
    )
    const container = screen.getByTestId("stMarkdownContainer")
    expect(container.querySelector("br")).toHaveStyle("display: inline-block")
    expect(container).toHaveStyle("white-space: nowrap")
  })

  it("inlines display math when truncating", () => {
    render(
      <StyledStreamlitMarkdown isCaption={false} isInDialog={false} truncate>
        <div className="katex-display">x + y</div>
      </StyledStreamlitMarkdown>
    )
    expect(screen.getByText("x + y")).toHaveStyle("display: inline")
  })

  it("doesn't render links when disableLinks is true", () => {
    // Valid markdown further restricted with buttons to eliminate links
    const source = "[Link text](www.example.com)"
    render(
      <StreamlitMarkdown
        source={source}
        allowHTML={false}
        isLabel
        disableLinks
      />
    )
    const tag = screen.getByText("Link text")
    expect(tag instanceof HTMLAnchorElement).toBe(false)
  })

  // Test for markdown syntax escaping in labels (https://github.com/streamlit/streamlit/issues/7359)
  // These characters/patterns would normally create markdown elements that get stripped,
  // leaving empty labels. Escaping preserves them as plain text.
  const markdownEscapingCases = [
    // Unordered list markers
    { input: "-", expected: "-", description: "single hyphen" },
    { input: "+", expected: "+", description: "single plus" },
    { input: "*", expected: "*", description: "single asterisk" },
    { input: "- text", expected: "- text", description: "hyphen with text" },
    { input: "+ text", expected: "+ text", description: "plus with text" },
    { input: "* text", expected: "* text", description: "asterisk with text" },
    {
      input: "  - indented",
      expected: "- indented",
      description: "indented hyphen",
    },
    // Ordered list markers
    { input: "1.", expected: "1.", description: "single ordered marker" },
    {
      input: "1. text",
      expected: "1. text",
      description: "ordered with text",
    },
    { input: "99.", expected: "99.", description: "multi-digit ordered" },
    { input: "1)", expected: "1)", description: "ordered with paren" },
    // Blockquote markers
    { input: ">", expected: ">", description: "single blockquote" },
    {
      input: "> text",
      expected: "> text",
      description: "blockquote with text",
    },
    // Heading markers
    { input: "#", expected: "#", description: "single hash" },
    { input: "##", expected: "##", description: "double hash" },
    { input: "# text", expected: "# text", description: "heading with text" },
  ]

  it.each(markdownEscapingCases)(
    "preserves markdown syntax in labels - $description",
    ({ input, expected }) => {
      render(<StreamlitMarkdown source={input} allowHTML={false} isLabel />)
      const markdownText = screen.getByText(expected)
      expect(markdownText).toBeInTheDocument()

      // Should be rendered as plain paragraph text, not special elements
      const tagName = markdownText.nodeName.toLowerCase()
      expect(tagName).toBe("p")

      cleanup()
    }
  )

  // Patterns that should NOT be escaped (no space after marker)
  const nonEscapingCases = [
    {
      input: "not-a-list",
      expected: "not-a-list",
      description: "hyphen mid-word",
    },
    {
      input: "#hashtag",
      expected: "#hashtag",
      description: "hash without space",
    },
    { input: "1.5", expected: "1.5", description: "decimal number" },
    {
      input: "1\\. Already escaped",
      expected: "1. Already escaped",
      description: "pre-escaped ordered list",
    },
    {
      input: "\\- Already escaped",
      expected: "- Already escaped",
      description: "pre-escaped unordered list",
    },
  ]

  it.each(nonEscapingCases)(
    "does not escape non-markdown patterns in labels - $description",
    ({ input, expected }) => {
      render(<StreamlitMarkdown source={input} allowHTML={false} isLabel />)
      const markdownText = screen.getByText(expected)
      expect(markdownText).toBeInTheDocument()
      cleanup()
    }
  )

  it("renders emphasis markdown in labels", () => {
    // *italic label* should render as emphasized text, not be escaped
    render(
      <StreamlitMarkdown source="*italic label*" allowHTML={false} isLabel />
    )
    const emphasisText = screen.getByText("italic label")
    expect(emphasisText).toBeInTheDocument()
    expect(emphasisText.tagName.toLowerCase()).toBe("em")
    cleanup()
  })

  it("renders smaller text sizing when isLabel is true", () => {
    const source = "Here is some label text"
    render(<StreamlitMarkdown source={source} allowHTML={false} isLabel />)

    const textTag = screen.getByText("Here is some label text")
    expect(textTag).toBeInTheDocument()

    // All widget labels use the smaller font size for the markdown container
    const markdownContainer = screen.getByTestId("stMarkdownContainer")
    expect(markdownContainer).toHaveStyle("font-size: 0.875rem")
  })

  it("renders smaller text sizing when isToast is true", () => {
    const source = "Here is some toast text"
    render(<StreamlitMarkdown source={source} allowHTML={false} isToast />)

    const textTag = screen.getByText("Here is some toast text")
    expect(textTag).toBeInTheDocument()

    // Use the smaller font size for the markdown container
    const markdownContainer = screen.getByTestId("stMarkdownContainer")
    expect(markdownContainer).toHaveStyle("font-size: 0.875rem")
  })

  it("renders bold label text when boldLabel is true", () => {
    const source = "Here is some checkbox label text"
    render(
      <StreamlitMarkdown source={source} allowHTML={false} isLabel boldLabel />
    )

    const textTag = screen.getByText("Here is some checkbox label text")
    expect(textTag).toHaveStyle("font-weight: 600")
  })

  it("colours text properly", () => {
    const textColors = mockTheme.emotion.colors

    // Assert a literal value so the test doesn't only compare the theme against itself.
    expect(textColors.redTextColor).toBe("#9E303B")

    const colorMapping = new Map([
      ["red", textColors.redTextColor],
      ["orange", textColors.orangeTextColor],
      ["yellow", textColors.yellowTextColor],
      ["blue", textColors.blueTextColor],
      ["green", textColors.greenTextColor],
      ["violet", textColors.violetTextColor],
      ["gray", textColors.grayTextColor],
      ["grey", textColors.grayTextColor],
      ["rainbow", "rgba(0, 0, 0, 0)"],
    ])

    colorMapping.forEach(function (style, color) {
      const source = `:${color}[text]`
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      const markdown = screen.getByText("text")
      const tagName = markdown.nodeName.toLowerCase()
      expect(tagName).toBe("span")
      expect(markdown).toHaveStyle(`color: ${style}`)
      expect(markdown).toHaveClass("stMarkdownColoredText")

      // Removes rendered StreamlitMarkdown component before next case run
      cleanup()
    })
  })

  it("properly adds custom material icon", () => {
    const source = `:material/search: Icon`
    render(<StreamlitMarkdown source={source} allowHTML={false} />)
    const markdown = screen.getByText("search")
    const tagName = markdown.nodeName.toLowerCase()
    expect(tagName).toBe("span")
    expect(markdown).toHaveStyle(`font-family: Material Symbols Rounded`)
    expect(markdown).toHaveStyle(`user-select: none`)
    expect(markdown).toHaveStyle(`vertical-align: bottom`)
    expect(markdown).toHaveAttribute("translate", "no")
    expect(markdown).not.toHaveTextContent("Icon")
    expect(markdown.parentElement).toHaveTextContent("Icon")
  })

  it.each([
    {
      source: ":material/search: Icon",
      adjacent: "Icon",
      iconName: "search icon",
    },
    {
      source: "Hello :material/search:",
      adjacent: "Hello",
      iconName: "search icon",
    },
    {
      source: ":material/settings: Section",
      adjacent: "Section",
      iconName: "settings icon",
    },
  ])(
    "keeps adjacent copy next to a material icon ($source)",
    ({ source, adjacent, iconName }) => {
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      const icon = screen.getByRole("img", { name: iconName })
      expect(icon.tagName.toLowerCase()).toBe("span")
      expect(icon).not.toHaveTextContent(adjacent)
      expect(icon.parentElement).toHaveTextContent(adjacent)
    }
  )

  it("does not remove unknown directive", () => {
    const source = `test :foo test:test :`
    render(<StreamlitMarkdown source={source} allowHTML={false} />)
    const markdown = screen.getByText("test :foo test:test :")
    expect(markdown).toBeInTheDocument()
  })

  it("converts unsupported text directives to plain text", () => {
    // Text directives use the syntax :name[content]
    // Unsupported ones should render as :name (prefix only, content lost)
    const source = `test :unknown[content] end`
    render(<StreamlitMarkdown source={source} allowHTML={false} />)
    const markdown = screen.getByText("test :unknown end")
    expect(markdown).toBeVisible()
  })

  it("properly adds background colors", () => {
    backgroundColorMapping.forEach(function (style, color) {
      const source = `:${color}-background[text]`
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      const markdown = screen.getByText("text")
      const tagName = markdown.nodeName.toLowerCase()
      expect(tagName).toBe("span")
      expect(markdown).toHaveStyle(`background-color: ${style}`)

      // Removes rendered StreamlitMarkdown component before next case run
      cleanup()
    })
  })

  it("properly adds rainbow background color", () => {
    const { redbg, orangebg, yellowbg, greenbg, bluebg, violetbg, purplebg } =
      bgColors
    const rainbowGradient = `linear-gradient(to right, ${redbg}, ${orangebg}, ${yellowbg}, ${greenbg}, ${bluebg}, ${violetbg}, ${purplebg})`

    const source = `:rainbow-background[text]`
    render(<StreamlitMarkdown source={source} allowHTML={false} />)
    const markdown = screen.getByText("text")
    const tagName = markdown.nodeName.toLowerCase()
    expect(tagName).toBe("span")
    expect(markdown).toHaveStyle(`background: ${rainbowGradient}`)
  })

  it("renders small text properly", () => {
    const source = `:small[text]`
    render(<StreamlitMarkdown source={source} allowHTML={false} />)
    const markdown = screen.getByText("text")
    const tagName = markdown.nodeName.toLowerCase()
    expect(tagName).toBe("span")
    expect(markdown).toHaveStyle(
      `font-size: ${mockTheme.emotion.fontSizes.sm}`
    )
  })

  it("renders shimmer text with correct class", () => {
    render(
      <StreamlitMarkdown source=":shimmer[Loading...]" allowHTML={false} />
    )
    const element = screen.getByText("Loading...")
    expect(element.tagName.toLowerCase()).toBe("span")
    expect(element).toHaveClass("stMarkdownShimmer")
  })

  it("does not apply shimmer class to regular text", () => {
    render(
      <StreamlitMarkdown
        source="Regular text without shimmer"
        allowHTML={false}
      />
    )
    const element = screen.getByText("Regular text without shimmer")
    expect(element).not.toHaveClass("stMarkdownShimmer")
  })

  it("renders shimmer nested inside color directive with correct DOM structure", () => {
    render(
      <StreamlitMarkdown
        source=":red[:shimmer[Loading...]]"
        allowHTML={false}
      />
    )
    const shimmerElement = screen.getByText("Loading...")
    expect(shimmerElement).toHaveClass("stMarkdownShimmer")
    // Outer :red[] still applies; shimmer inherits that color.
    const parentSpan = shimmerElement.parentElement
    expect(parentSpan).not.toBeNull()
    expect(parentSpan).toHaveClass("stMarkdownColoredText")
    // The color style should be applied (the exact value comes from the theme)
    expect(parentSpan).toHaveAttribute("style")
    expect(parentSpan?.getAttribute("style")).toContain("color:")
  })

  it("applies truncate styles when truncate is true", () => {
    const source = "This is some text that should be truncated"
    render(<StreamlitMarkdown source={source} allowHTML={false} truncate />)
    const container = screen.getByTestId("stMarkdownContainer")
    expect(container).toHaveStyle("overflow: hidden")
    expect(container).toHaveStyle("white-space: nowrap")
    expect(container).toHaveStyle("text-overflow: ellipsis")
    expect(container).toHaveStyle("line-height: normal")
    expect(screen.getByText(source)).toHaveStyle("line-height: normal")
  })

  it("inherits line height when truncating if requested", () => {
    const source = "This text should preserve its parent's line height"
    render(
      <StreamlitMarkdown
        source={source}
        allowHTML={false}
        truncate
        inheritLineHeight
      />
    )
    const container = screen.getByTestId("stMarkdownContainer")
    expect(container).toHaveStyle("line-height: inherit")
    expect(screen.getByText(source)).toHaveStyle("line-height: inherit")
    expect(container).toHaveStyle("white-space: nowrap")
    expect(container).toHaveStyle("text-overflow: ellipsis")
  })

  it("does not apply truncate styles when truncate is false", () => {
    const source = "This is some text that should not be truncated"
    render(<StreamlitMarkdown source={source} allowHTML={false} />)
    const container = screen.getByTestId("stMarkdownContainer")
    expect(container).not.toHaveStyle("white-space: nowrap")
  })

  it("does not apply a negative bottom margin to a standalone divider", () => {
    render(<StreamlitMarkdown source="---" allowHTML={false} isDivider />)
    const marginBottom = Number.parseFloat(
      getComputedStyle(screen.getByTestId("stMarkdownContainer")).marginBottom
    )
    expect(marginBottom).toBe(0)
  })

  it.each([
    ["dividerGap 1rem", "1rem", "1rem"],
    ["the 2em default", undefined, "2em"],
  ])("applies %s as the hr margin", (_name, dividerGap, expected) => {
    render(
      <StreamlitMarkdown
        source="---"
        allowHTML={false}
        isDivider
        dividerGap={dividerGap}
      />
    )
    const hr = screen.getByTestId("stMarkdownContainer").querySelector("hr")
    expect(hr).not.toBeNull()
    expect(getComputedStyle(hr as HTMLElement).marginTop).toBe(expected)
    expect(getComputedStyle(hr as HTMLElement).marginBottom).toBe(expected)
  })

  it("applies a negative bottom margin to body markdown", () => {
    render(<StreamlitMarkdown source="Hello" allowHTML={false} />)
    const marginBottom = Number.parseFloat(
      getComputedStyle(screen.getByTestId("stMarkdownContainer")).marginBottom
    )
    expect(marginBottom).toBeLessThan(0)
  })

  it("does not stretch truncated widget labels to 100% width", () => {
    render(
      <StreamlitMarkdown
        source="Compact label"
        allowHTML={false}
        isLabel
        truncate
      />
    )
    expect(screen.getByTestId("stMarkdownContainer")).not.toHaveStyle({
      width: "100%",
    })
  })

  it.each([
    { source: "$315K of $1.46M quota", description: "dollar amounts" },
    { source: "$ x + y $", description: "a padded formula" },
  ])(
    "renders $description as plain text when there is no formula",
    ({ source }: { source: string }) => {
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      const container = screen.getByTestId("stMarkdownContainer")
      expect(container).toHaveTextContent(source)
      expect(container.querySelector("code")).toBeNull()
    }
  )

  it("renders a formula right after an escaped dollar sign", async () => {
    render(<StreamlitMarkdown source={"Price: \\$$p$"} allowHTML={false} />)
    const container = screen.getByTestId("stMarkdownContainer")
    await waitFor(() => {
      expect(container.querySelector(".katex")).not.toBeNull()
    })
    expect(container).toHaveTextContent("Price: $")
    expect(container.querySelectorAll(".katex")).toHaveLength(1)
  })

  it("renders math when the source contains a formula", async () => {
    render(<StreamlitMarkdown source="Energy: $E=mc^2$" allowHTML={false} />)
    const container = screen.getByTestId("stMarkdownContainer")
    // KaTeX is lazy-loaded, so the formula renders asynchronously.
    await waitFor(() => {
      expect(container.querySelector(".katex")).not.toBeNull()
    })
    expect(container).not.toHaveTextContent("$")
  })

  it("renders escaped dollar signs next to a formula as text", async () => {
    render(
      <StreamlitMarkdown
        source={"costs \\$5 where $r$ is the rate"}
        allowHTML={false}
      />
    )
    const container = screen.getByTestId("stMarkdownContainer")
    await waitFor(() => {
      expect(container.querySelector(".katex")).not.toBeNull()
    })
    expect(container).toHaveTextContent("costs $5 where")
    expect(container.querySelectorAll(".katex")).toHaveLength(1)
  })

  it("renders dollar amounts in labels as plain text", () => {
    render(
      <StreamlitMarkdown
        source="Buy for $5 or $10"
        allowHTML={false}
        isLabel
      />
    )
    const container = screen.getByTestId("stMarkdownContainer")
    expect(container).toHaveTextContent("Buy for $5 or $10")
    expect(container.querySelector("code")).toBeNull()
  })

  it("renders a bold dollar range cut off mid-stream as text", () => {
    render(
      <StreamlitMarkdown
        source="**Price: $5-$"
        allowHTML={false}
        unterminatedParsing
      />
    )
    const container = screen.getByTestId("stMarkdownContainer")
    expect(container.querySelector("strong")).toHaveTextContent("Price: $5-$")
    expect(container.querySelector("code")).toBeNull()
  })

  it("renders a finished formula in bold mid-stream", async () => {
    render(
      <StreamlitMarkdown
        source="Result: **$2^n$"
        allowHTML={false}
        unterminatedParsing
      />
    )
    const container = screen.getByTestId("stMarkdownContainer")
    await waitFor(() => {
      expect(container.querySelector("strong .katex")).not.toBeNull()
    })
    expect(container).not.toHaveTextContent("$")
  })

  it("renders an unfinished display math block while streaming", async () => {
    render(
      <StreamlitMarkdown
        source={"Result:\n\n$$\nx^2"}
        allowHTML={false}
        unterminatedParsing
      />
    )
    const container = screen.getByTestId("stMarkdownContainer")
    await waitFor(() => {
      expect(container.querySelector(".katex-display")).not.toBeNull()
    })
    expect(container).not.toHaveTextContent("$$")
  })

  // Custom color directive tests
  describe("custom color directive", () => {
    it("applies custom foreground color with hex value", () => {
      const source = `:color[custom text]{foreground="#FF5733"}`
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      const markdown = screen.getByText("custom text")
      expect(markdown.tagName.toLowerCase()).toBe("span")
      expect(markdown).toHaveStyle("color: #FF5733")
      expect(markdown).toHaveClass("stMarkdownColoredText")
    })

    it("applies custom background color with hex value", () => {
      const source = `:color[custom text]{background="#FF5733"}`
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      const markdown = screen.getByText("custom text")
      expect(markdown.tagName.toLowerCase()).toBe("span")
      expect(markdown).toHaveStyle("background-color: #FF5733")
      expect(markdown).toHaveClass("stMarkdownColoredBackground")
    })

    it("applies both foreground and background colors", () => {
      // Note: directive attributes are space-separated, not comma-separated
      const source = `:color[text]{foreground="#FFFFFF" background="#000000"}`
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      const markdown = screen.getByText("text")
      expect(markdown.tagName.toLowerCase()).toBe("span")
      expect(markdown).toHaveStyle("color: #FFFFFF")
      expect(markdown).toHaveStyle("background-color: #000000")
      // Should use background class when both are present for proper styling
      expect(markdown).toHaveClass("stMarkdownColoredBackground")
    })

    it("applies custom color with 3-digit hex", () => {
      const source = `:color[text]{foreground="#F00"}`
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      const markdown = screen.getByText("text")
      expect(markdown).toHaveStyle("color: #F00")
    })

    it("applies custom color with named color", () => {
      const source = `:color[text]{foreground="red"}`
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      const markdown = screen.getByText("text")
      // Named colors are normalized by the browser to rgb() format
      expect(markdown).toHaveStyle("color: rgb(255, 0, 0)")
    })

    it("renders content as plain text when color values are invalid", () => {
      const source = `:color[text]{foreground="notacolor"}`
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      // Invalid colors should still render the content as plain text
      const markdown = screen.getByText("text")
      expect(markdown.tagName.toLowerCase()).toBe("span")
      // Should not have any style attribute when color is invalid
      expect(markdown).not.toHaveAttribute("style")
    })

    it("ignores potential XSS in color values and renders content safely", () => {
      const source = `:color[text]{foreground="javascript:alert(1)"}`
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      // Invalid/dangerous colors should still render the content as plain text
      const markdown = screen.getByText("text")
      expect(markdown.tagName.toLowerCase()).toBe("span")
      // Should not have the dangerous value in any attribute
      expect(markdown).not.toHaveAttribute("style")
    })

    it("applies only valid colors when mixed with invalid colors", () => {
      // Test partial validity: foreground is valid, background is invalid
      const source = `:color[text]{foreground="red" background="notacolor"}`
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      const markdown = screen.getByText("text")
      expect(markdown.tagName.toLowerCase()).toBe("span")
      // Only the valid foreground color should be applied
      expect(markdown).toHaveStyle("color: rgb(255, 0, 0)")
      // Background should not be applied since it's invalid
      expect(markdown).not.toHaveStyle("background-color: notacolor")
      // Should use text class since no valid background
      expect(markdown).toHaveClass("stMarkdownColoredText")
    })

    it("renders as plain span when used without attributes", () => {
      const source = `:color[text]`
      render(<StreamlitMarkdown source={source} allowHTML={false} />)
      const markdown = screen.getByText("text")
      expect(markdown.tagName.toLowerCase()).toBe("span")
      // Should not have any style when no attributes are provided
      expect(markdown).not.toHaveAttribute("style")
      // Should not have the colored text class
      expect(markdown).not.toHaveClass("stMarkdownColoredText")
      expect(markdown).not.toHaveClass("stMarkdownColoredBackground")
    })
  })
})

const getCustomCodeTagProps = (
  props: Partial<CustomCodeTagProps> = {}
): CustomCodeTagProps => ({
  children: `import streamlit as st

st.write("Hello")
`,
  ...props,
})

describe("CustomCodeTag Element", () => {
  it("should render without crashing", async () => {
    const props = getCustomCodeTagProps()
    render(<CustomCodeTag {...props} />)

    const stCode = await screen.findByTestId("stCode")
    expect(stCode).toBeVisible()
  })

  it("should render as plaintext", async () => {
    const props = getCustomCodeTagProps({ className: "language-plaintext" })
    render(<CustomCodeTag {...props} />)

    const stCode = await screen.findByTestId("stCode")
    expect(stCode.innerHTML.indexOf(`class="language-plaintext"`)).not.toBe(-1)
  })

  it("should render copy button when code block has content", async () => {
    const props = getCustomCodeTagProps({
      children: "i am not empty",
    })
    render(<CustomCodeTag {...props} />)
    await screen.findByTestId("stCode")
    const copyButton = screen.getByLabelText(/copy to clipboard/i, {
      selector: "button",
    })

    expect(copyButton).toBeEnabled()
    expect(
      screen.queryByRole("button", { name: /copy to clipboard/i })
    ).not.toBeInTheDocument()
  })

  it("should not render copy button when code block is empty", async () => {
    const props = getCustomCodeTagProps({
      children: "",
    })
    render(<CustomCodeTag {...props} />)

    // Wait for the component to load
    await screen.findByTestId("stCode")

    // queryBy returns null vs. error
    const copyButton = screen.queryByRole("button")

    expect(copyButton).toBeNull()
  })

  it("should render inline", () => {
    const props = getCustomCodeTagProps({ inline: true })
    const { baseElement } = render(<CustomCodeTag {...props} />)
    const codeWithoutClass = baseElement.innerHTML.replace(
      /class="(.*)"/,
      'class="foo"'
    )

    expect(codeWithoutClass).toBe(
      '<div><code class="foo">' +
        "import streamlit as st\n\n" +
        'st.write("Hello")\n' +
        "</code></div>"
    )
  })

  it.each([
    [null, ""],
    [undefined, ""],
    ["null", "null"],
    ["undefined", "undefined"],
  ])("renders children '%s' as '%s'", (children, expected) => {
    const props = getCustomCodeTagProps({ children })
    render(<CustomCodeTag {...props} />)
    expect(screen.getByTestId("stCode")).toHaveTextContent(expected)
  })
})

describe("mermaid code blocks", () => {
  const mermaidSource = "```mermaid\ngraph TD\n  A-->B\n```"

  it("renders a mermaid code block as a diagram when not streaming", async () => {
    render(<StreamlitMarkdown source={mermaidSource} allowHTML={false} />)

    // The lazy-loaded MermaidChart renders with the stMermaidChart test id.
    // MermaidChart replaces its loading stMermaidChart container once
    // rendering finishes, which can detach a node returned by findByTestId
    // before toBeVisible runs, so query and assert together in waitFor.
    await waitFor(() => {
      expect(screen.getByTestId("stMermaidChart")).toBeVisible()
    })
    // It must not fall back to a syntax-highlighted code block.
    expect(screen.queryByTestId("stCode")).not.toBeInTheDocument()
  })

  it("renders a mermaid code block as syntax-highlighted code while streaming", async () => {
    render(
      <StreamlitMarkdown
        source={mermaidSource}
        allowHTML={false}
        unterminatedParsing={true}
      />
    )

    // While streaming, the (possibly partial) mermaid block is shown as code
    // to avoid flickering and error states from incomplete diagram source.
    expect(await screen.findByTestId("stCode")).toBeVisible()
    expect(screen.queryByTestId("stMermaidChart")).not.toBeInTheDocument()
  })
})

describe("CustomPreTag", () => {
  it("should render without crashing", () => {
    const props = getCustomCodeTagProps()
    render(<CustomPreTag {...props} />)

    const preTag = screen.getByTestId("stMarkdownPre")
    const tagName = preTag.nodeName.toLowerCase()

    expect(preTag).toBeInTheDocument()
    expect(tagName).toBe("div")
    expect(preTag).toHaveTextContent(
      'import streamlit as st st.write("Hello")'
    )
  })

  describe("remend integration (streaming markdown)", () => {
    it.each([
      ["**incomplete bold", "incomplete bold", "STRONG"],
      ["*incomplete italic", "incomplete italic", "EM"],
      ["`incomplete code", "incomplete code", "CODE"],
      ["**complete bold** text", "complete bold", "STRONG"],
    ])(
      "completes incomplete markdown when unterminatedParsing=true: %s -> %s (%s)",
      (source, expectedText, expectedTag) => {
        render(
          <StreamlitMarkdown
            source={`This is ${source}`}
            allowHTML={false}
            unterminatedParsing={true}
          />
        )
        const element = screen.getByText(expectedText)
        expect(element).toBeVisible()
        expect(element.tagName).toBe(expectedTag)
      }
    )

    it.each([
      [
        "isLabel=true",
        { isLabel: true, allowHTML: false, unterminatedParsing: true },
      ],
      [
        "allowHTML=true",
        { isLabel: false, allowHTML: true, unterminatedParsing: true },
      ],
      [
        "unterminatedParsing=false",
        { isLabel: false, allowHTML: false, unterminatedParsing: false },
      ],
      ["unterminatedParsing not set", { isLabel: false, allowHTML: false }],
    ])("does NOT apply remend when %s", async (_, props) => {
      const source = "Content with **incomplete bold"
      render(<StreamlitMarkdown source={source} {...props} />)
      // Wait for content to render (allowHTML=true triggers async plugin load)
      const textElement = await screen.findByText(source, { exact: false })
      expect(textElement).toBeVisible()
      const container = screen.getByTestId("stMarkdownContainer")
      expect(container.querySelector("strong")).toBeNull()
    })

    describe("directive completion during streaming", () => {
      it.each([
        // Incomplete directives - should be completed without artifact
        [":red[incomplete text", "incomplete text"],
        [":blue[streaming", "streaming"],
        [":red-background[highlighted", "highlighted"],
        [":small[small text", "small text"],
        // Complete directive - should render normally
        [":red[complete]", "complete"],
      ])(
        "renders directive %s without streamdown:incomplete-link artifact",
        (source, expectedText) => {
          render(
            <StreamlitMarkdown
              source={`This is ${source}`}
              allowHTML={false}
              unterminatedParsing={true}
            />
          )

          expect(screen.getByText(expectedText)).toBeVisible()

          const container = screen.getByTestId("stMarkdownContainer")
          expect(container.textContent).not.toContain(
            "streamdown:incomplete-link"
          )
        }
      )

      it("completes nested incomplete directives", () => {
        render(
          <StreamlitMarkdown
            source=":red-background[:rainbow[nested text"
            allowHTML={false}
            unterminatedParsing={true}
          />
        )

        const container = screen.getByTestId("stMarkdownContainer")
        expect(container.textContent).toContain("nested text")
        expect(container.textContent).not.toContain(
          "streamdown:incomplete-link"
        )
      })

      it("does not close non-directive brackets in markdown links", () => {
        // This tests the fix for the issue where `:red[text] and [link`
        // would incorrectly close the `[link` bracket too.
        // The handler should only close directive brackets, not markdown link brackets.
        render(
          <StreamlitMarkdown
            source=":red[red text] and [incomplete link"
            allowHTML={false}
            unterminatedParsing={true}
          />
        )

        const container = screen.getByTestId("stMarkdownContainer")
        expect(container.textContent).toContain("red text")
        // The important thing is that no streamdown artifact appears and no extra ]
        // is appended that would break the rendering
        expect(container.textContent).not.toContain(
          "streamdown:incomplete-link"
        )
        // Should not have extra closing brackets added for non-directive [
        expect(container.textContent).not.toContain("link]")
      })

      it("handles nested brackets inside directives", () => {
        // This tests the fix for `:red[text [link` where a non-directive `[`
        // appears inside an open directive. The handler should track nested brackets
        // to ensure proper balancing.
        render(
          <StreamlitMarkdown
            source=":red[text [link"
            allowHTML={false}
            unterminatedParsing={true}
          />
        )

        const container = screen.getByTestId("stMarkdownContainer")
        // The text should be rendered without the artifact
        expect(container.textContent).toContain("text [link")
        expect(container.textContent).not.toContain(
          "streamdown:incomplete-link"
        )
      })
    })
  })
})

describe("CustomMediaTag", () => {
  const mockNode = { tagName: "img" } as Element
  const mockProps = {
    src: "test-image.jpg",
    alt: "Test image",
  }

  it.each([
    { resourceCrossOriginMode: "anonymous" },
    { resourceCrossOriginMode: "use-credentials" },
    { resourceCrossOriginMode: undefined },
  ] as const)(
    "should render img element without crossOrigin attribute when StreamlitConfig.BACKEND_BASE_URL is not set",
    ({ resourceCrossOriginMode }) => {
      renderWithContexts(<CustomMediaTag node={mockNode} {...mockProps} />, {
        libConfigContext: {
          resourceCrossOriginMode,
        },
      })

      const imgElement = screen.getByRole("img")

      expect(imgElement).not.toHaveAttribute("crossOrigin")
      expect(imgElement).toHaveAttribute("src", "test-image.jpg")
      expect(imgElement).toHaveAttribute("alt", "Test image")
    }
  )

  describe("with BACKEND_BASE_URL set", () => {
    beforeEach(() => {
      globalThis.__mockStreamlitConfig.BACKEND_BASE_URL =
        "https://backend.example.com:8080/app"
    })

    afterEach(() => {
      globalThis.__mockStreamlitConfig = {}
    })

    it.each([
      {
        tagName: "img",
        expected: "anonymous",
        resourceCrossOriginMode: "anonymous" as const,
        src: "/media/image.jpg",
        extraProps: { alt: "Test image" },
        scenario: "img with relative URL and anonymous mode",
      },
      {
        tagName: "video",
        expected: "use-credentials",
        resourceCrossOriginMode: "use-credentials" as const,
        src: "/media/video.mp4",
        extraProps: { controls: true },
        scenario: "video with relative URL and use-credentials mode",
      },
      {
        tagName: "img",
        expected: "anonymous",
        resourceCrossOriginMode: "anonymous" as const,
        src: "https://backend.example.com:8080/media/image.jpg",
        extraProps: { alt: "Test image" },
        scenario:
          "img with same origin as BACKEND_BASE_URL and anonymous mode",
      },
      {
        tagName: "video",
        expected: "use-credentials",
        resourceCrossOriginMode: "use-credentials" as const,
        src: "https://backend.example.com:8080/media/video.mp4",
        extraProps: { controls: true },
        scenario:
          "video with same origin as BACKEND_BASE_URL and use-credentials mode",
      },
    ])(
      "should render $tagName element with crossOrigin='$expected' when $scenario",
      ({ tagName, expected, resourceCrossOriginMode, src, extraProps }) => {
        const node = { tagName } as Element
        const props = { src, ...extraProps }

        const { container } = renderWithContexts(
          <CustomMediaTag node={node} {...props} />,
          {
            libConfigContext: {
              resourceCrossOriginMode,
            },
          }
        )

        const element =
          tagName === "img"
            ? screen.getByRole("img")
            : container.querySelector(tagName)

        expect(element).toBeTruthy()
        expect(element).toHaveAttribute("crossOrigin", expected)
        expect(element).toHaveAttribute("src", src)
      }
    )

    it.each([
      {
        tagName: "audio",
        resourceCrossOriginMode: undefined,
        src: "/media/audio.mp3",
        extraProps: { controls: true },
        scenario: "audio with relative URL and undefined mode",
      },
      {
        tagName: "img",
        resourceCrossOriginMode: undefined,
        src: "https://backend.example.com:8080/media/image.jpg",
        extraProps: { alt: "Test image" },
        scenario:
          "img with same origin as BACKEND_BASE_URL and undefined mode",
      },
      {
        tagName: "img",
        resourceCrossOriginMode: "anonymous" as const,
        src: "https://external.example.com/media/image.jpg",
        extraProps: { alt: "Test image" },
        scenario: "img with different hostname than BACKEND_BASE_URL",
      },
      {
        tagName: "video",
        resourceCrossOriginMode: "anonymous" as const,
        src: "https://backend.example.com:9000/media/video.mp4",
        extraProps: { controls: true },
        scenario:
          "video with same origin as BACKEND_BASE_URL and different port",
      },
      {
        tagName: "audio",
        resourceCrossOriginMode: "anonymous" as const,
        src: "http://backend.example.com:8080/media/audio.mp3",
        extraProps: { controls: true },
        scenario:
          "audio with same origin as BACKEND_BASE_URL and different protocol",
      },
    ])(
      "should render $tagName element without crossOrigin when $scenario",
      ({ tagName, resourceCrossOriginMode, src, extraProps }) => {
        const node = { tagName } as Element
        const props = { src, ...extraProps }

        const { container } = renderWithContexts(
          <CustomMediaTag node={node} {...props} />,
          {
            libConfigContext: {
              resourceCrossOriginMode,
            },
          }
        )

        const element =
          tagName === "img"
            ? screen.getByRole("img")
            : container.querySelector(tagName)

        expect(element).toBeTruthy()
        expect(element).not.toHaveAttribute("crossOrigin")
        expect(element).toHaveAttribute("src", src)
      }
    )
  })
})
