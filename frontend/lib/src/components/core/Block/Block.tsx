/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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
  type JSX,
  type ReactElement,
  type ReactNode,
  useContext,
  useMemo,
} from "react"

import {
  Block as BlockProto,
  streamlit,
  type ThemeOverride,
} from "@streamlit/protobuf"

import { BlockNode } from "~lib/AppNode"
import {
  FlexContext,
  FlexContextProvider,
  getHasDefiniteHeight,
  type IFlexContext,
} from "~lib/components/core/Layout/FlexContext"
import { STEP_BLOCK_ATTRIBUTE } from "~lib/components/core/Layout/stepConnector"
import {
  extractLayoutSubElement,
  useLayoutStyles,
} from "~lib/components/core/Layout/useLayoutStyles"
import {
  Direction,
  getDirectionOfBlock,
  type MinFlexElementWidth,
  shouldWidthStretch,
} from "~lib/components/core/Layout/utils"
import { ScopedThemeProvider } from "~lib/components/core/ScopedThemeProvider"
import { ScriptRunContext } from "~lib/components/core/ScriptRunContext"
import Card from "~lib/components/elements/Card/Card"
import ChatMessage from "~lib/components/elements/ChatMessage/ChatMessage"
import Dialog from "~lib/components/elements/Dialog/Dialog"
import Expander from "~lib/components/elements/Expander/Expander"
import Popover from "~lib/components/elements/Popover/Popover"
import Tabs, { type TabProps } from "~lib/components/elements/Tabs/Tabs"
import { PRINT_FIXED_HEIGHT_ATTRIBUTE } from "~lib/components/shared/printPageBreak"
import { ToolbarScrollBoundary } from "~lib/components/shared/Toolbar/ToolbarScrollBoundary"
import Form from "~lib/components/widgets/Form/Form"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import { useScrollToBottom } from "~lib/hooks/useScrollToBottom"
import { sizes } from "~lib/theme/primitives/sizes"
import type { ThemeOverrideSurfaceFlags } from "~lib/theme/resolveThemeOverride"
import { notNullOrUndefined } from "~lib/util/utils"

import { GridContainer } from "./GridContainer"
import { RenderNodeVisitor } from "./RenderNodeVisitor"
import { SkeletonSlotContents } from "./SkeletonPlaceholders"
import {
  PRINT_BORDERED_COLUMN_CLASS,
  StyledColumn,
  StyledDialogContentEndPad,
  StyledFlexContainerBlock,
  type StyledFlexContainerBlockProps,
  StyledLayoutWrapper,
} from "./styled-components"
import {
  NO_SKELETON_SLOT,
  type SkeletonSlot,
  useSkeletonSlot,
} from "./useSkeletonSlot"
import {
  assignDividerColor,
  type BaseBlockProps,
  checkFlexContainerBackwardsCompatibile,
  convertKeyToClassName,
  getBorderBackwardsCompatible,
  getClassnamePrefix,
  getColumnGapConfig,
  getKeyFromId,
  isComponentStale,
  shouldActivateScrollToBottom,
  shouldComponentBeEnabled,
  shouldHideStaleDialog,
} from "./utils"

const ChildRenderer = (props: BlockPropsWithoutWidth): ReactNode => {
  // Handle cycling of colors for dividers:
  assignDividerColor(props.node, useEmotionTheme())

  const {
    node,
    widgetsDisabled,
    disableFullscreenMode,
    endpoints,
    widgetMgr,
    uploadClient,
    componentRegistry,
  } = props

  // Memoize traversal to avoid recomputing during resize events.
  // All props are included in deps to satisfy exhaustive-deps lint rule.
  // The singleton props (endpoints, widgetMgr, etc.) never change references,
  // so including them doesn't cause unnecessary recomputation.
  const elements = useMemo(
    () =>
      RenderNodeVisitor.collectReactElements({
        node,
        widgetsDisabled,
        disableFullscreenMode,
        endpoints,
        widgetMgr,
        uploadClient,
        componentRegistry,
      }),
    [
      node,
      widgetsDisabled,
      disableFullscreenMode,
      endpoints,
      widgetMgr,
      uploadClient,
      componentRegistry,
    ]
  )

  return elements
}

/**
 * Maps a column's vertical alignment to the justify-content of its contents.
 * The column itself stretches to the row height, so its contents are aligned
 * inside it instead of shrinking the column.
 */
const COLUMN_CONTENT_JUSTIFY: Partial<
  Record<BlockProto.Column.VerticalAlignment, BlockProto.FlexContainer.Justify>
> = {
  [BlockProto.Column.VerticalAlignment.CENTER]:
    BlockProto.FlexContainer.Justify.JUSTIFY_CENTER,
  [BlockProto.Column.VerticalAlignment.BOTTOM]:
    BlockProto.FlexContainer.Justify.JUSTIFY_END,
}

/**
 * Layout wrapper overrides for a stretch-height container or form, keyed by
 * its parent's direction. The block fills its parent but grows to fit taller
 * content instead of letting it spill past its border. Tabs don't use these
 * because they scroll inside the active panel instead.
 */
const STRETCH_BLOCK_WRAPPER_STYLES = {
  /**
   * Replaces the `height: 100%` from `useLayoutStyles` with a flex basis, so
   * the block's automatic minimum size is its content height. The flexed size
   * still counts as definite for nested stretch children.
   */
  [Direction.VERTICAL]: { height: "auto", flex: "0 1 100%" },
  /**
   * Drops the `maxHeight: 100%` from `useLayoutStyles`, so taller content can
   * grow the block past a fixed-height row. In a single-line row
   * (`wrap=False`), `align-self: stretch` keeps the wrapper at the row height,
   * so the inner block grows by overflowing it and the row scrolls to it.
   */
  [Direction.HORIZONTAL]: { maxHeight: undefined },
} as const

/** Derives a block's FlexContextProvider height props from its height config. */
const getHeightContextProps = (
  heightConfig: streamlit.HeightConfig.$Properties | null | undefined
): { hasFixedHeight: boolean; hasStretchHeight: boolean } => ({
  hasFixedHeight:
    (heightConfig?.pixelHeight ?? 0) > 0 || (heightConfig?.remHeight ?? 0) > 0,
  hasStretchHeight: heightConfig?.useStretch ?? false,
})

/** Derives a block's FlexContextProvider width props from its width config. */
const getWidthContextProps = (
  widthConfig: streamlit.WidthConfig.$Properties | null | undefined
): {
  parentWidth: number | undefined
  hasContentWidth: boolean
  hasFixedWidth: boolean
} => ({
  // The pixel width, if the container has a fixed width.
  parentWidth: widthConfig?.pixelWidth ?? undefined,
  hasContentWidth: widthConfig?.useContent ?? false,
  hasFixedWidth:
    (widthConfig?.pixelWidth ?? 0) > 0 || (widthConfig?.remWidth ?? 0) > 0,
})

interface ContainerContentsWrapperProps extends BaseBlockProps {
  node: BlockNode
  height: React.CSSProperties["height"]
  isRoot?: boolean
  /** Extra in-flow space after the last widget. Used by side-drawer dialogs. */
  padContentEnd?: boolean
  /**
   * Height config that decides whether stretch-height children get a
   * definite height. Defaults to the node's own config. Tab panels pass the
   * tab container's config because the tab nodes have none.
   */
  heightConfig?: streamlit.HeightConfig.$Properties | null
}

export const ContainerContentsWrapper = (
  props: ContainerContentsWrapperProps
): ReactElement => {
  const parentContext = useContext(FlexContext)
  const columnAlignment = props.node.deltaBlock.column?.verticalAlignment
  const isColumn = notNullOrUndefined(props.node.deltaBlock.column)
  const heightContextProps = getHeightContextProps(
    props.heightConfig ?? props.node.deltaBlock.heightConfig
  )

  const defaultStyles: StyledFlexContainerBlockProps = {
    direction: Direction.VERTICAL,
    flex: 1,
    gap: { gapSize: streamlit.GapSize.SMALL },
    height: props.height,
    // Print keeps flex only when this block's `height: 100%` is definite:
    // - A side-by-side row stretches its columns, so a column's height is
    //   definite. A row that stacks in print overrides this with its own rules.
    // - Forms, expanders, and chat messages have a definite height only when
    //   their own height config sets one.
    hasDefiniteHeight:
      isColumn ||
      getHasDefiniteHeight({ ...heightContextProps, parentContext }),
    // eslint-disable-next-line streamlit-custom/no-hardcoded-theme-values
    border: false,
    justify: notNullOrUndefined(columnAlignment)
      ? COLUMN_CONTENT_JUSTIFY[columnAlignment]
      : undefined,
  }

  return (
    <FlexContextProvider
      direction={Direction.VERTICAL}
      isRoot={props.isRoot}
      // True only when this node is itself an `st.columns` column, so auto wrap
      // stays compact for the column's direct children. Deliberately not inherited
      // from parentContext. Nested providers that use this wrapper (form, expander,
      // tabs, …) are not columns, so the flag resets to false. Nested st.container
      // resets the same way because FlexBoxContainer only sets this prop when the
      // node is a column or grid cell.
      isDirectlyInColumn={isColumn}
      {...heightContextProps}
      parentContext={parentContext}
    >
      <StyledFlexContainerBlock
        {...defaultStyles}
        className={getClassnamePrefix(Direction.VERTICAL)}
        data-testid={getClassnamePrefix(Direction.VERTICAL)}
      >
        <ChildRenderer {...props} />
        {props.padContentEnd === true && (
          <StyledDialogContentEndPad
            aria-hidden="true"
            data-testid="stDialogContentEndPad"
          />
        )}
      </StyledFlexContainerBlock>
    </FlexContextProvider>
  )
}

interface FlexBoxContainerProps extends BaseBlockProps {
  node: BlockNode
  /** The block's skeleton state, from `BlockNodeRenderer`. */
  skeletonSlot?: SkeletonSlot
  /** Which of the scoped theme's surface styles (background, text color) this container paints. */
  scopedSurface?: ThemeOverrideSurfaceFlags
}

/**
 * Whether a `grid.cell()` block fills its grid cell.
 *
 * The cell block has no height of its own, so without this its stretch
 * children would size to their content instead of matching the row. The
 * filling block applies the grid's `vertical_alignment` to its children.
 */
function shouldFillGridCell(
  deltaBlock: BlockProto,
  flexContext: IFlexContext | null
): boolean {
  return (
    notNullOrUndefined(deltaBlock.gridCell) &&
    Boolean(flexContext?.fillAvailableHeight)
  )
}

export const FlexBoxContainer = (
  props: FlexBoxContainerProps
): ReactElement => {
  const direction = getDirectionOfBlock(props.node.deltaBlock)
  const parentContext = useContext(FlexContext)
  const skeletonSlot = props.skeletonSlot ?? NO_SKELETON_SLOT

  const activateScrollToBottom = shouldActivateScrollToBottom(props.node)
  const scrollContainerRef = useScrollToBottom<HTMLDivElement>(
    activateScrollToBottom
  )

  const layout_styles = useLayoutStyles({
    element: props.node.deltaBlock,
    subElement: extractLayoutSubElement(props.node.deltaBlock),
  })

  // Absent wrap on a FlexContainer message means nowrap. This is also
  // backwards compatible, since older messages did not set wrap.
  const wrap = props.node.deltaBlock.flexContainer?.wrap ?? false
  // A horizontal container with `wrap=false` (including st.columns(wrap=False))
  // keeps its elements in a single row and scrolls horizontally when they
  // don't fit, instead of wrapping.
  const enableHorizontalScroll = direction === Direction.HORIZONTAL && !wrap

  const fillGridCell = shouldFillGridCell(props.node.deltaBlock, parentContext)
  // Only a fixed row height is definite. In a content row, the cell grows
  // with the row, and stretch charts keep their default height as a minimum.
  const fillDefiniteGridCell =
    fillGridCell && parentContext?.hasDefiniteHeight === true

  const styles: StyledFlexContainerBlockProps = {
    gap:
      // This is backwards compatible with old proto messages since previously
      // the gap size was defaulted to small.
      props.node.deltaBlock.flexContainer?.gapConfig ?? {
        gapSize: streamlit.GapSize.SMALL,
      },
    direction: direction,
    $wrap: wrap,
    overflow: layout_styles.overflow,
    overflowX: enableHorizontalScroll ? ("auto" as const) : undefined,
    border: getBorderBackwardsCompatible(props.node.deltaBlock),
    // Block height. A filling grid cell uses 100% and min-height 0.
    // - stretch: `flex: 1` fills the LayoutWrapper, which does the sizing. An
    //   auto height lets taller content grow the wrapper instead of overflowing.
    // - pixel: set here so the block can scroll.
    height: fillGridCell
      ? "100%"
      : props.node.deltaBlock.heightConfig?.useStretch === true
        ? "auto"
        : layout_styles.height,
    minHeight: fillGridCell ? 0 : undefined,
    // A filling grid cell, and a stretch block in a definite-height parent,
    // fill a definite height through flex, so print keeps flex for them
    // despite their percentage or auto height.
    hasDefiniteHeight:
      fillGridCell ||
      (props.node.deltaBlock.heightConfig?.useStretch === true
        ? parentContext?.hasDefiniteHeight === true
        : undefined),
    // Flex properties are set on the LayoutWrapper.
    flex: "1",
    align: props.node.deltaBlock.flexContainer?.align,
    justify: props.node.deltaBlock.flexContainer?.justify,
    $fillJustify: fillGridCell ? parentContext?.fillJustify : undefined,
    $applyBackgroundColor: props.scopedSurface?.applyBackgroundColor,
    $applyTextColor: props.scopedSurface?.applyTextColor,
  }

  const userKey = getKeyFromId(props.node.deltaBlock.id)

  const { parentWidth, hasContentWidth, hasFixedWidth } = getWidthContextProps(
    props.node.deltaBlock.widthConfig
  )
  const heightContextProps = getHeightContextProps(
    props.node.deltaBlock.heightConfig
  )

  return (
    <FlexContextProvider
      direction={direction}
      wrap={wrap}
      parentWidth={parentWidth}
      hasContentWidth={hasContentWidth}
      hasFixedWidth={hasFixedWidth}
      // Keeps auto wrap compact for direct children of a column or grid cell.
      isDirectlyInColumn={
        notNullOrUndefined(props.node.deltaBlock.column) ||
        notNullOrUndefined(props.node.deltaBlock.gridCell)
      }
      // Stretch children of a definite-height cell take leftover space.
      verticalStretchGrows={fillDefiniteGridCell}
      {...heightContextProps}
      // A fixed-height grid cell is a definite-height column even though the
      // cell block has no height config of its own. Set this after the height
      // props so it wins over a content-sized cell.
      hasFixedHeight={
        fillDefiniteGridCell || heightContextProps.hasFixedHeight
      }
      parentContext={parentContext}
    >
      <StyledFlexContainerBlock
        {...styles}
        className={[
          getClassnamePrefix(direction),
          convertKeyToClassName(userKey),
        ]
          .filter(Boolean)
          .join(" ")}
        data-testid={getClassnamePrefix(direction)}
        {...{
          [PRINT_FIXED_HEIGHT_ATTRIBUTE]:
            direction === Direction.VERTICAL &&
            heightContextProps.hasFixedHeight
              ? "true"
              : undefined,
        }}
        data-test-wrap={String(wrap)}
        ref={scrollContainerRef}
        data-test-scroll-behavior={
          activateScrollToBottom ? "scroll-to-bottom" : "normal"
        }
        $canShowOverlay={skeletonSlot.canShowOverlay}
        $showsInlineSkeleton={skeletonSlot.showsInlineSkeleton}
        aria-busy={
          skeletonSlot.showsInlineSkeleton ||
          skeletonSlot.showsOverlay ||
          undefined
        }
      >
        <SkeletonSlotContents slot={skeletonSlot}>
          <ToolbarScrollBoundary
            isScrollable={layout_styles.overflow === "auto"}
            scrollContainerRef={scrollContainerRef}
          >
            <ChildRenderer {...props} />
          </ToolbarScrollBoundary>
        </SkeletonSlotContents>
      </StyledFlexContainerBlock>
    </FlexContextProvider>
  )
}

/** Wraps a flex container in the provider for its `theme` override. */
function ScopedFlexBoxContainer({
  themeOverride,
  ...props
}: FlexBoxContainerProps & {
  themeOverride: ThemeOverride.$Properties
}): ReactElement {
  return (
    <ScopedThemeProvider override={themeOverride}>
      {surface => <FlexBoxContainer {...props} scopedSurface={surface} />}
    </ScopedThemeProvider>
  )
}

export interface BlockPropsWithoutWidth extends BaseBlockProps {
  node: BlockNode
}

const LARGE_STRETCH_BEHAVIOR = new Set(["tabContainer"])
const MEDIUM_STRETCH_BEHAVIOR = new Set(["chatInput"])

export const BlockNodeRenderer = (
  props: BlockPropsWithoutWidth
): ReactElement | null => {
  const { node } = props
  const { scriptRunState, scriptRunId, fragmentIdsThisRun } =
    useContext(ScriptRunContext)
  const flexContext = useContext(FlexContext)
  const skeletonSlot = useSkeletonSlot(node)

  let minStretchBehavior: MinFlexElementWidth
  if (LARGE_STRETCH_BEHAVIOR.has(node.deltaBlock.type ?? "")) {
    minStretchBehavior = "14rem"
  } else if (MEDIUM_STRETCH_BEHAVIOR.has(node.deltaBlock.type ?? "")) {
    minStretchBehavior = "8rem"
  } else if (node.deltaBlock.type === "card") {
    // A card's header has to work down to the minimum st.grid column width.
    minStretchBehavior = sizes.gridMinColumnWidth
  } else if (node.deltaBlock.type === "chatMessage") {
    if (node.isEmpty) {
      minStretchBehavior = "8rem"
    }
  } else if (
    node.deltaBlock.type === "flexContainer" ||
    node.deltaBlock.type === "gridContainer" ||
    node.deltaBlock.column ||
    node.deltaBlock.expandable
  ) {
    if (!node.isEmpty) {
      minStretchBehavior = "8rem"
    }
  }
  // Blocks in a single-line row need a minimum width, so the row scrolls
  // instead of collapsing them.
  const isInSingleLineRow =
    flexContext?.direction === Direction.HORIZONTAL &&
    flexContext.wrap === false
  if (isInSingleLineRow) {
    minStretchBehavior ??= "8rem"
  }

  const styles = useLayoutStyles({
    element: node.deltaBlock,
    subElement: extractLayoutSubElement(node.deltaBlock),
    minStretchBehavior,
  })

  // Firefox and WebKit ignore the flex basis when a content-width row sizes to
  // its blocks, so the row would be too narrow without a `min-width`. Blocks in
  // other content-width containers keep sizing to their content.
  const blockMinWidth = isInSingleLineRow ? styles.minWidth : undefined

  const fillGridCell = shouldFillGridCell(node.deltaBlock, flexContext)

  // An empty loading block takes space only while it shows its inline
  // skeleton. Otherwise it is hidden like an empty `st.container()`, so it
  // adds no gap, including during the grace period.
  if (
    node.isEmpty &&
    (!node.deltaBlock.allowEmpty ||
      (notNullOrUndefined(node.deltaBlock.loading) &&
        !skeletonSlot.showsInlineSkeleton))
  ) {
    return null
  }

  const enable = shouldComponentBeEnabled("", scriptRunState)
  const isStale = isComponentStale(
    enable,
    node,
    scriptRunState,
    scriptRunId,
    fragmentIdsThisRun
  )

  const childProps = { ...props, node }

  // Disable fullscreen mode if already disabled by parent
  // (e.g., via libConfig or ancestor dialog/popover),
  // or if this block itself is a dialog or popover
  const disableFullscreenMode =
    props.disableFullscreenMode === true ||
    notNullOrUndefined(node.deltaBlock.dialog) ||
    notNullOrUndefined(node.deltaBlock.popover)

  // Transparent blocks group elements in the backend tree without adding DOM.
  // Children render directly in the parent's flex context.
  if (node.deltaBlock.transparent) {
    return (
      <ChildRenderer
        {...childProps}
        disableFullscreenMode={disableFullscreenMode}
      />
    )
  }

  let containerElement: ReactElement | undefined
  // Whether the CSS key class (st-key-*) is applied on StyledLayoutWrapper.
  // Gating this per container so we can analyze each one to confirm that
  // applying it on the wrapper makes sense. Currently enabled for expander
  // and popover only.
  let keyClassOnWrapper = false

  // Marks the wrapper as a timeline step so the parent flex container can let
  // the step's connector line bridge the gap to an adjacent step. Empty steps
  // must be marked too: they draw no connector of their own, but the preceding
  // step extends its line to whatever step follows it, which is how a trailing
  // empty step terminates a timeline at its icon.
  const isStepBlock =
    node.deltaBlock.expandable?.type === BlockProto.Expandable.Type.STEP

  const isStretchHeight = node.deltaBlock.heightConfig?.useStretch ?? false
  // Stretch containers, including grids, grow with their content. They fill a
  // height-bounded parent and get taller when the content does. An integer
  // height is what turns a grid into a scrollport.
  const stretchWrapperStyles = isStretchHeight
    ? STRETCH_BLOCK_WRAPPER_STYLES[
        flexContext?.direction ?? Direction.VERTICAL
      ]
    : undefined
  // A filling grid cell wins over the stretch-container wrapper.
  const layoutWrapperStyles = fillGridCell
    ? { ...styles, height: "100%", flex: "1 1 auto", minHeight: 0 }
    : { ...styles, ...stretchWrapperStyles }

  const userKey = getKeyFromId(node.deltaBlock.id)
  const child: ReactElement = (
    <ContainerContentsWrapper
      {...childProps}
      disableFullscreenMode={disableFullscreenMode}
      height="100%"
    />
  )

  if (checkFlexContainerBackwardsCompatibile(node.deltaBlock)) {
    const themeOverride = node.deltaBlock.theme
    containerElement = notNullOrUndefined(themeOverride) ? (
      <ScopedFlexBoxContainer
        {...childProps}
        themeOverride={themeOverride}
        skeletonSlot={skeletonSlot}
      />
    ) : (
      <FlexBoxContainer {...childProps} skeletonSlot={skeletonSlot} />
    )
  }

  if (node.deltaBlock.gridContainer) {
    containerElement = <GridContainer {...childProps} />
  }

  if (node.deltaBlock.dialog) {
    // Hide leftover dialogs from a previous full-app run as soon as the next
    // full-app run starts. Stale-node cleanup waits until the run finishes,
    // which would leave the overlay up during blocking work (issue #9405).
    // Same unmount as that later prune. Do not go through Dialog's onClose:
    // that path is user dismiss and would newly fire on_dismiss.
    // Re-opening the same dialog in this run remounts it when the new delta
    // arrives; keeping a dialog open across st.rerun() is not supported.
    if (
      shouldHideStaleDialog(
        node,
        scriptRunState,
        scriptRunId,
        fragmentIdsThisRun
      )
    ) {
      return null
    }

    const dialog = node.deltaBlock.dialog as BlockProto.Dialog
    const isDrawer =
      dialog.position === BlockProto.Dialog.DialogPosition.LEFT ||
      dialog.position === BlockProto.Dialog.DialogPosition.RIGHT
    return (
      <Dialog
        element={dialog}
        deltaMsgReceivedAt={node.deltaMsgReceivedAt}
        widgetMgr={props.widgetMgr}
        fragmentId={node.fragmentId}
      >
        <ContainerContentsWrapper
          {...childProps}
          disableFullscreenMode={disableFullscreenMode}
          height="100%"
          padContentEnd={isDrawer}
        />
      </Dialog>
    )
  }

  if (node.deltaBlock.expandable) {
    keyClassOnWrapper = true
    containerElement = (
      <Expander
        isStale={isStale}
        element={node.deltaBlock.expandable as BlockProto.Expandable}
        empty={node.isEmpty}
        widgetMgr={props.widgetMgr}
        // eslint-disable-next-line @typescript-eslint/prefer-nullish-coalescing -- blank block id means unset
        blockId={node.deltaBlock.id || undefined}
        fragmentId={node.fragmentId}
      >
        {child}
      </Expander>
    )
  }

  if (node.deltaBlock.card) {
    keyClassOnWrapper = true
    // The card's children are its body, then its `header_extras` slot. An
    // empty slot renders nothing.
    const renderCardSlot = (index: number): ReactNode => {
      const slot = node.children[index]
      if (!(slot instanceof BlockNode) || slot.isEmpty) {
        return null
      }
      return (
        <BlockNodeRenderer
          {...childProps}
          node={slot}
          disableFullscreenMode={disableFullscreenMode}
        />
      )
    }
    containerElement = (
      <Card
        element={node.deltaBlock.card as BlockProto.Card}
        {...getHeightContextProps(node.deltaBlock.heightConfig)}
        {...getWidthContextProps(node.deltaBlock.widthConfig)}
        isStale={isStale}
        headerExtras={renderCardSlot(BlockProto.Card.Child.HEADER_EXTRAS)}
        body={renderCardSlot(BlockProto.Card.Child.BODY)}
        themeOverride={node.deltaBlock.theme}
      />
    )
  }

  if (node.deltaBlock.popover) {
    keyClassOnWrapper = true
    containerElement = (
      <Popover
        empty={node.isEmpty}
        element={node.deltaBlock.popover as BlockProto.Popover}
        stretchWidth={shouldWidthStretch(node.deltaBlock.widthConfig)}
        widgetMgr={props.widgetMgr}
        // eslint-disable-next-line @typescript-eslint/prefer-nullish-coalescing -- blank block id means unset
        blockId={node.deltaBlock.id || undefined}
        fragmentId={node.fragmentId}
      >
        {child}
      </Popover>
    )
  }

  if (node.deltaBlock.type === "form") {
    const { formId, clearOnSubmit, enterToSubmit, border } = node.deltaBlock
      .form as BlockProto.Form
    containerElement = (
      <Form
        formId={formId}
        clearOnSubmit={clearOnSubmit}
        enterToSubmit={enterToSubmit}
        widgetMgr={props.widgetMgr}
        border={border}
        overflow={styles.overflow}
        isStretchHeight={isStretchHeight}
      >
        {child}
      </Form>
    )
  }

  if (node.deltaBlock.chatMessage) {
    containerElement = (
      <ChatMessage
        element={node.deltaBlock.chatMessage as BlockProto.ChatMessage}
        endpoints={props.endpoints}
      >
        {child}
      </ChatMessage>
    )
  }

  if (node.deltaBlock.column) {
    return (
      <StyledColumn
        weight={node.deltaBlock.column.weight ?? 0}
        gap={getColumnGapConfig(node.deltaBlock.column)}
        verticalAlignment={
          node.deltaBlock.column.verticalAlignment ?? undefined
        }
        showBorder={node.deltaBlock.column.showBorder ?? false}
        showDivider={node.deltaBlock.column.showDivider ?? false}
        // Inherit parent row wrap; default true when FlexContext is absent.
        $wrap={flexContext?.wrap ?? true}
        className={[
          "stColumn",
          node.deltaBlock.column.showBorder === true
            ? PRINT_BORDERED_COLUMN_CLASS
            : undefined,
        ]
          .filter(Boolean)
          .join(" ")}
        data-testid="stColumn"
      >
        {child}
      </StyledColumn>
    )
  }

  if (node.deltaBlock.tabContainer) {
    // Only pixel / stretch heights actually constrain the tab container. A
    // `height="content"` config yields `styles.height === "auto"`, which
    // shouldn't switch tabs into the fill-and-scroll layout — that would clip
    // content that legitimately overflows (tooltips, focus rings, drop
    // shadows).
    const heightConfig = node.deltaBlock.heightConfig
    const hasConstrainingHeight =
      notNullOrUndefined(heightConfig) && heightConfig.useContent !== true
    const contentHeight = hasConstrainingHeight ? "100%" : "auto"
    const renderTabContent = (
      mappedChildProps: JSX.IntrinsicAttributes & BlockPropsWithoutWidth
    ): ReactElement => {
      // avoid circular dependency where Tab uses VerticalBlock but VerticalBlock uses tabs
      return (
        <ContainerContentsWrapper
          {...mappedChildProps}
          height={contentHeight}
          heightConfig={heightConfig}
        />
      )
    }
    // We can't use StyledLayoutWrapper for tabs currently because of the horizontal scrolling
    // management that is handled in the Tabs component. TODO(lwilby): Investigate whether it makes
    // sense to consolidate that logic with the StyledLayoutWrapper.
    const tabsProps: TabProps = {
      ...childProps,
      isStale,
      renderTabContent,
      width: styles.width,
      height: hasConstrainingHeight ? styles.height : undefined,
      flex: styles.flex,
      minWidth: blockMinWidth,
      alignSelf: styles.alignSelf,
      minHeight: styles.minHeight,
      maxHeight: styles.maxHeight,
      fragmentId: node.fragmentId,
    }
    return <Tabs {...tabsProps} />
  }

  if (containerElement) {
    return (
      <StyledLayoutWrapper
        data-testid="stLayoutWrapper"
        {...{ [STEP_BLOCK_ATTRIBUTE]: isStepBlock ? "true" : undefined }}
        className={convertKeyToClassName(
          keyClassOnWrapper ? userKey : undefined
        )}
        {...layoutWrapperStyles}
        minWidth={blockMinWidth}
        hasDefiniteHeight={
          isStretchHeight && flexContext?.hasDefiniteHeight === true
        }
      >
        {containerElement}
      </StyledLayoutWrapper>
    )
  }

  return child
}

export const VerticalBlock = (props: BlockPropsWithoutWidth): ReactElement => {
  // Deprecated. Use FlexBoxContainer instead.
  return <FlexBoxContainer {...props} />
}
