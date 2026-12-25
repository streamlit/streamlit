# Interaction catalog

Living list of composition shapes that have caused production bugs. Use this when
QA-testing container, layout, sizing, nesting, portal, or shared-style changes.
Add a shape when a confirmed bug escapes QA or e2e.

Shapes are patterns to reproduce, not full tests. Wire the feature under test
into the matching shapes and assert geometry (see `e2e_playwright.shared.geometry_utils`).

## Layout / sizing / scroll / wrap / stretch

| ID | Shape | Why it matters | Seed bugs |
|----|-------|----------------|-----------|
| L1 | `st.container(horizontal=True, wrap=False)` with several default-width `st.metric(..., border=True)` children; narrow the viewport | Stretch/default-width children shrink to empty boxes instead of keeping a min size and scrolling | #18569 |
| L2 | `st.container(horizontal=True)` (wrap on) with `st.metric(..., height="stretch", border=True)` inside a short column/card next to a tall neighbor. Do not wrap stretch children in an extra content-sized container — that hides the overflow. | Stretch height uses the wrong containing block after wrap and paints over content below | #18568 |
| L3 | Fixed-height container (`height=N`) with `height="stretch"` children | Stretch children can collapse to 0px and disappear | #18482 |
| L4 | Fixed pixel-height `st.dataframe` / `st.data_editor` above other elements; resize the frame | Oversized frame can draw over siblings after drag-resize | #18018 |
| L5 | Fixed-height `st.tabs` with stacked charts/dataframes; print or constrained height | Content clips instead of scrolling or growing | #18206 |
| L6 | Horizontal container with `width="content"` vs default/`"stretch"` children of the same element | Content-width path often works while the default path breaks | #18569 |

## Nesting / parents

| ID | Shape | Why it matters | Seed bugs |
|----|-------|----------------|-----------|
| N1 | Feature inside `st.columns` (uneven ratios) and inside `st.card` | Column + card change available width/height and containing blocks | #18568 |
| N2 | Feature inside `st.form`, `st.expander`, `st.dialog`, and `st.sidebar` | Different layout contexts and overflow rules | sidebar/widget bugs e.g. #17585 |
| N3 | Feature nested in itself (container in container, card in card) | Nested flex/height resolution often diverges from one level | #18568 adjacent |
| N4 | Writing from a fragment into an outside container / empty slot | Execution and layout boundaries interact | #17612, #17563 |

## Portals / overlays

| ID | Shape | Why it matters | Seed bugs |
|----|-------|----------------|-----------|
| P1 | Open `st.popover`, `st.selectbox`, `st.multiselect`, `st.date_input`, `st.tooltip` help, and `st.dialog` from inside the new layout/theme context | Portals can escape scoped styles or clip against overflow parents | layout portal coverage gaps |
| P2 | Overflowing trigger labels with `wrap=False` on buttons / pills / segmented control | Ellipsis vs overflow vs parent scroll | existing e2e coverage; still re-check in new parents |

## Shared style / theme

| ID | Shape | Why it matters | Seed bugs |
|----|-------|----------------|-----------|
| T1 | Opposite-mode `base` / background flip with elements that use secondary, link, code, and chart colors | Spot-checking primary/bg/text misses token resets | #18564 follow-ups, #18514, #17665 |
| T2 | Theme change after first chart render (candlestick/waterfall/plotly) | First paint can stick after theme switch | #18514, #17665 |

## How to use in QA

1. Classify the PR (container / sizing / nesting / portals / theme).
2. Select every shape in those classes from this catalog.
3. Prefer `e2e_playwright.shared.qa_composition` to render troublemaker children and parent contexts instead of inventing a thin catalog.
4. Assert with `e2e_playwright.shared.geometry_utils` (boxes, inside-parent, min size, scrollability). Do not stop at "element is visible".
5. When a new confirmed bug is composition-shaped, add a row here before closing the loop.
