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

import { lazy, type ReactElement, useContext } from "react"

import {
  type Alert as AlertProto,
  type AudioInput as AudioInputProto,
  type Audio as AudioProto,
  type BidiComponent as BidiComponentProto,
  type ButtonGroup as ButtonGroupProto,
  type Button as ButtonProto,
  type CameraInput as CameraInputProto,
  type ChatInput as ChatInputProto,
  type Checkbox as CheckboxProto,
  type Code as CodeProto,
  type ColorPicker as ColorPickerProto,
  type ComponentInstance as ComponentInstanceProto,
  type Dataframe as DataframeProto,
  type DateInput as DateInputProto,
  type DateTimeInput as DateTimeInputProto,
  type DeckGlJsonChart as DeckGlJsonChartProto,
  type DownloadButton as DownloadButtonProto,
  type EChartsChart as EChartsChartProto,
  type Exception as ExceptionProto,
  type Feedback as FeedbackProto,
  type FileUploader as FileUploaderProto,
  type GraphVizChart as GraphVizChartProto,
  type Heading as HeadingProto,
  type Help as HelpProto,
  type Html as HtmlProto,
  type IFrame as IFrameProto,
  type ImageList as ImageListProto,
  type Json as JsonProto,
  type LinkButton as LinkButtonProto,
  type Markdown as MarkdownProto,
  type MenuButton as MenuButtonProto,
  type Metric as MetricProto,
  type MultiSelect as MultiSelectProto,
  type NumberInput as NumberInputProto,
  type PageLink as PageLinkProto,
  type Pagination as PaginationProto,
  type PlotlyChart as PlotlyChartProto,
  type Progress as ProgressProto,
  type Radio as RadioProto,
  type Selectbox as SelectboxProto,
  Skeleton as SkeletonProto,
  type Slider as SliderProto,
  type Spinner as SpinnerProto,
  type Table as TableProto,
  type TextArea as TextAreaProto,
  type TextInput as TextInputProto,
  type Text as TextProto,
  type TimeInput as TimeInputProto,
  type Toast as ToastProto,
  type VegaLiteChart as VegaLiteChartProto,
  type Video as VideoProto,
} from "@streamlit/protobuf"

import type { ElementNode } from "~lib/AppNode"
// Load (non-lazy) elements.
import { FlexContext } from "~lib/components/core/Layout/FlexContext"
import { SINGLE_LINE_ROW_MIN_WIDTH } from "~lib/components/core/Layout/useLayoutStyles"
import Maybe from "~lib/components/core/Maybe/Maybe"
import { ScriptRunContext } from "~lib/components/core/ScriptRunContext"
import AlertElement from "~lib/components/elements/AlertElement/AlertElement"
import { getAlertElementKind } from "~lib/components/elements/AlertElement/utils"
import ExceptionElement from "~lib/components/elements/ExceptionElement/ExceptionElement"
import Help from "~lib/components/elements/Help/Help"
import Markdown from "~lib/components/elements/Markdown/Markdown"
import { AppSkeleton } from "~lib/components/elements/Skeleton/AppSkeleton"
import { Skeleton } from "~lib/components/elements/Skeleton/Skeleton"
import TextElement from "~lib/components/elements/TextElement/TextElement"
import Heading from "~lib/components/shared/StreamlitMarkdown/Heading"
// Imported statically: the wrapper lazy-loads the DataFrame chunk itself and
// renders a pixel-height fallback while it loads.
import { LazyDataFrame } from "~lib/components/widgets/DataFrame/LazyDataFrame"
import { FormSubmitContent } from "~lib/components/widgets/Form/FormSubmitContent"
import { useRequiredContext } from "~lib/hooks/useRequiredContext"

import { ElementContainer } from "./ElementContainer"
import {
  ElementContainerConfig,
  MinStretchWidth,
  PrintLayout,
} from "./ElementContainerConfig"
import { RetainedElementContext } from "./RetainedElementContext"
import { StyledSpace } from "./styled-components"
import {
  type BaseBlockProps,
  isComponentStale,
  shouldComponentBeEnabled,
} from "./utils"

// Lazy-load elements.
const Table = lazy(() => import("~lib/components/elements/Table/Table"))
const ArrowVegaLiteChart = lazy(
  () =>
    import("~lib/components/elements/ArrowVegaLiteChart/ArrowVegaLiteChart")
)
const Audio = lazy(() => import("~lib/components/elements/Audio/Audio"))
const Balloons = lazy(
  () => import("~lib/components/elements/Balloons/Balloons")
)
const DeckGlJsonChart = lazy(
  () => import("~lib/components/elements/DeckGlJsonChart/DeckGlJsonChart")
)
const EChartsChart = lazy(
  () => import("~lib/components/elements/EChartsChart/EChartsChart")
)
const GraphVizChart = lazy(
  () => import("~lib/components/elements/GraphVizChart/GraphVizChart")
)
const Html = lazy(() => import("~lib/components/elements/Html/Html"))
const IFrame = lazy(() => import("~lib/components/elements/IFrame/IFrame"))
const ImageList = lazy(
  () => import("~lib/components/elements/ImageList/ImageList")
)
const Json = lazy(() => import("~lib/components/elements/Json/Json"))
const LinkButton = lazy(
  () => import("~lib/components/elements/LinkButton/LinkButton")
)
const Metric = lazy(() => import("~lib/components/elements/Metric/Metric"))
const PageLink = lazy(
  () => import("~lib/components/elements/PageLink/PageLink")
)
const PlotlyChart = lazy(
  () => import("~lib/components/elements/PlotlyChart/PlotlyChart")
)
const Progress = lazy(
  () => import("~lib/components/elements/Progress/Progress")
)
const Snow = lazy(() => import("~lib/components/elements/Snow/Snow"))
const Spinner = lazy(() => import("~lib/components/elements/Spinner/Spinner"))
const StreamlitSyntaxHighlighter = lazy(
  () => import("~lib/components/elements/CodeBlock/StreamlitSyntaxHighlighter")
)
const Toast = lazy(() => import("~lib/components/elements/Toast/Toast"))
const Video = lazy(() => import("~lib/components/elements/Video/Video"))

// Lazy-load widgets.
const AudioInput = lazy(
  () => import("~lib/components/widgets/AudioInput/AudioInput")
)
const Button = lazy(() => import("~lib/components/widgets/Button/Button"))
const ButtonGroup = lazy(
  () => import("~lib/components/widgets/ButtonGroup/ButtonGroup")
)
const ComponentInstance = lazy(
  () => import("~lib/components/widgets/CustomComponent/ComponentInstance")
)
const CameraInput = lazy(
  () => import("~lib/components/widgets/CameraInput/CameraInput")
)
const ChatInput = lazy(
  () => import("~lib/components/widgets/ChatInput/ChatInput")
)
const Checkbox = lazy(
  () => import("~lib/components/widgets/Checkbox/Checkbox")
)
const ColorPicker = lazy(
  () => import("~lib/components/widgets/ColorPicker/ColorPicker")
)
const DateInput = lazy(
  () => import("~lib/components/widgets/DateInput/DateInput")
)
const DateTimeInput = lazy(
  () => import("~lib/components/widgets/DateTimeInput/DateTimeInput")
)
const DownloadButton = lazy(
  () => import("~lib/components/widgets/DownloadButton/DownloadButton")
)
const Feedback = lazy(
  () => import("~lib/components/widgets/Feedback/Feedback")
)
const FileUploader = lazy(
  () => import("~lib/components/widgets/FileUploader/FileUploader")
)
const Multiselect = lazy(
  () => import("~lib/components/widgets/Multiselect/Multiselect")
)
const MenuButton = lazy(
  () => import("~lib/components/widgets/MenuButton/MenuButton")
)
const NumberInput = lazy(
  () => import("~lib/components/widgets/NumberInput/NumberInput")
)
const Pagination = lazy(
  () => import("~lib/components/widgets/Pagination/Pagination")
)
const Radio = lazy(() => import("~lib/components/widgets/Radio/Radio"))
const Selectbox = lazy(
  () => import("~lib/components/widgets/Selectbox/Selectbox")
)
const Slider = lazy(() => import("~lib/components/widgets/Slider/Slider"))
const TextArea = lazy(
  () => import("~lib/components/widgets/TextArea/TextArea")
)
const TextInput = lazy(
  () => import("~lib/components/widgets/TextInput/TextInput")
)
const TimeInput = lazy(
  () => import("~lib/components/widgets/TimeInput/TimeInput")
)

const BidiComponent = lazy(
  () => import("~lib/components/widgets/BidiComponent/BidiComponent")
)

const CHART_CONFIG = ElementContainerConfig.LARGE_OVERFLOW_VISIBLE.with({
  printLayout: PrintLayout.GRAPHIC,
})

// Keep overflow visible so an integer `height` (which otherwise sets
// `overflow: auto` on the element container) doesn't clip the drop shadow.
const ELEVATED_METRIC_CONFIG = ElementContainerConfig.DEFAULT.with({
  styleOverrides: { overflow: "visible" },
})
const ELEVATED_FIT_CONTENT_METRIC_CONFIG =
  ElementContainerConfig.FIT_CONTENT_ELEMENT.with({
    styleOverrides: { overflow: "visible" },
  })

const CONTENT_WIDTH_MARKDOWN_CONFIG = new ElementContainerConfig({
  styleOverrides: { width: "fit-content" },
})
// Text in a single-line row starts at 8rem, or at its content width if that is
// narrower, because its siblings don't shrink to make room. The large grow
// factor gives it nearly all free space until its text fits.
const SINGLE_LINE_ROW_MARKDOWN_CONFIG = CONTENT_WIDTH_MARKDOWN_CONFIG.with({
  styleOverrides: { flex: "9999 0 8rem", maxWidth: "fit-content" },
})

// Custom components v1 have no width config, so `useLayoutStyles` sets no
// minimum width for them.
const SINGLE_LINE_ROW_COMPONENT_CONFIG =
  ElementContainerConfig.FULL_WIDTH.with({
    styleOverrides: { minWidth: SINGLE_LINE_ROW_MIN_WIDTH },
  })

/** Returns the container config for a metric without a chart. */
function getChartlessMetricConfig(
  elevated: boolean,
  isInSingleLineRow: boolean
): ElementContainerConfig {
  // In a single-line row, metrics keep their content width so the row scrolls.
  // Elsewhere, fit-content would let a long value overflow a content-width
  // container.
  if (isInSingleLineRow) {
    return elevated
      ? ELEVATED_FIT_CONTENT_METRIC_CONFIG
      : ElementContainerConfig.FIT_CONTENT_ELEMENT
  }
  return elevated ? ELEVATED_METRIC_CONFIG : ElementContainerConfig.DEFAULT
}

export interface ElementNodeRendererProps extends BaseBlockProps {
  node: ElementNode
  /**
   * Whether this renders a retained copy of a displaced prior-run element.
   * Retained elements are hidden unless they hold focus.
   */
  isRetained?: boolean
}

interface RawElementNodeRendererProps extends ElementNodeRendererProps {
  isStale: boolean
}

function hideIfStale(
  isStale: boolean,
  component: ReactElement
): ReactElement | null {
  return isStale ? null : component
}

// Render ElementNodes (i.e. leaf nodes).
const RawElementNodeRenderer = (
  props: RawElementNodeRendererProps
): ReactElement | null => {
  const { node, isStale } = props
  const { isInRoot, isInHorizontalLayout, wrap } =
    useRequiredContext(FlexContext)

  const isInSingleLineRow = isInHorizontalLayout && wrap === false

  const elementProps = {
    disableFullscreenMode: props.disableFullscreenMode,
    widthConfig: node.element.widthConfig,
    heightConfig: node.element.heightConfig,
  }

  const widgetProps = {
    ...elementProps,
    widgetMgr: props.widgetMgr,
    disabled: props.widgetsDisabled,
    fragmentId: node.fragmentId,
    componentRegistry: props.componentRegistry,
  }

  switch (node.element.type) {
    case "alert": {
      const alertProto = node.element.alert as AlertProto
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <AlertElement
            icon={alertProto.icon}
            body={alertProto.body}
            title={alertProto.title}
            kind={getAlertElementKind(alertProto.format)}
            {...elementProps}
          />
        </ElementContainer>
      )
    }

    case "table": {
      const tableProto = node.element.table as TableProto
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_ELEMENT.with({
            printLayout: PrintLayout.FIXED_WIDTH,
          })}
          isStale={isStale}
        >
          <Table
            element={tableProto}
            elementHash={node.elementHash}
            {...elementProps}
          />
        </ElementContainer>
      )
    }

    case "audio":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_ELEMENT}
          isStale={isStale}
        >
          <Audio
            element={node.element.audio as AudioProto}
            endpoints={props.endpoints}
            {...elementProps}
            elementMgr={props.widgetMgr}
          />
        </ElementContainer>
      )

    case "balloons":
      // Specifically use node.scriptRunId vs. scriptRunId from context
      // See issue #10961: https://github.com/streamlit/streamlit/issues/10961
      return hideIfStale(
        isStale,
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <Balloons scriptRunId={node.scriptRunId} />
        </ElementContainer>
      )

    case "code": {
      const codeProto = node.element.code as CodeProto
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_ELEMENT}
          isStale={isStale}
        >
          <StreamlitSyntaxHighlighter
            language={codeProto.language}
            showLineNumbers={codeProto.showLineNumbers}
            wrapLines={codeProto.wrapLines}
          >
            {codeProto.codeText}
          </StreamlitSyntaxHighlighter>
        </ElementContainer>
      )
    }

    case "deckGlJsonChart": {
      const deckGlProto = node.element.deckGlJsonChart as DeckGlJsonChartProto
      return (
        <ElementContainer node={node} config={CHART_CONFIG} isStale={isStale}>
          <DeckGlJsonChart
            element={deckGlProto}
            // DeckGL chart can be used as a widget (when selections are activated) or
            // an element. We only want to set the key in case of it being used as a widget
            // since otherwise it might break some apps that show the same charts multiple times.
            // So we only compute an element ID if it's a widget, otherwise its an empty string.
            key={deckGlProto.id || undefined}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "helpInfo":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_ELEMENT}
          isStale={isStale}
        >
          <Help
            element={node.element.helpInfo as HelpProto}
            {...elementProps}
          />
        </ElementContainer>
      )

    case "empty":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <div className="stEmpty" data-testid="stEmpty" />
        </ElementContainer>
      )

    case "exception":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <ExceptionElement
            element={node.element.exception as ExceptionProto}
            {...elementProps}
          />
        </ElementContainer>
      )

    case "graphvizChart":
      return (
        <ElementContainer node={node} config={CHART_CONFIG} isStale={isStale}>
          <GraphVizChart
            element={node.element.graphvizChart as GraphVizChartProto}
            {...elementProps}
          />
        </ElementContainer>
      )

    case "heading":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <Heading
            element={node.element.heading as HeadingProto}
            {...elementProps}
          />
        </ElementContainer>
      )

    case "iframe":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_OVERFLOW_VISIBLE}
          isStale={isStale}
        >
          <IFrame
            element={node.element.iframe as IFrameProto}
            {...elementProps}
          />
        </ElementContainer>
      )

    case "imgs": {
      // The st.image element is potentially a list of images, so we defer the sizing to the ImageList component.
      // This also covers st.pyplot() which is a special case of st.image.
      //
      // Use "auto" when image has explicit non-stretch size (content/pixel/rem) to enable horizontal alignment (#12435).
      // Use "100%" when using stretch or when no width config is set to ensure container has dimensions for width calculation (#12678).
      //
      // Legacy behavior: When widthConfig is not set, the default is to stretch (use container width).
      // This is consistent with how useLayoutStyles handles missing config for other elements.
      const isUsingStretch =
        !node.element.widthConfig ||
        node.element.widthConfig.useStretch === true

      const config = isUsingStretch
        ? ElementContainerConfig.FULL_WIDTH
        : new ElementContainerConfig({
            styleOverrides: { width: "auto" },
          })

      return (
        <ElementContainer node={node} config={config} isStale={isStale}>
          <ImageList
            element={node.element.imgs as ImageListProto}
            endpoints={props.endpoints}
            {...elementProps}
          />
        </ElementContainer>
      )
    }

    case "json":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_ELEMENT}
          isStale={isStale}
        >
          <Json element={node.element.json as JsonProto} {...elementProps} />
        </ElementContainer>
      )

    case "markdown": {
      // Markdown "auto" width behavior:
      // When markdown has no explicit width config, apply container-aware sizing:
      // - In horizontal layouts: content width (fit-content)
      // - In vertical layouts: stretch (100%)
      const config = node.element.widthConfig
        ? ElementContainerConfig.DEFAULT
        : isInSingleLineRow
          ? SINGLE_LINE_ROW_MARKDOWN_CONFIG
          : isInHorizontalLayout
            ? CONTENT_WIDTH_MARKDOWN_CONFIG
            : ElementContainerConfig.FULL_WIDTH

      return (
        <ElementContainer node={node} config={config} isStale={isStale}>
          <Markdown
            element={node.element.markdown as MarkdownProto}
            {...elementProps}
          />
        </ElementContainer>
      )
    }

    case "metric": {
      const metricProto = node.element.metric as MetricProto
      const hasChart = metricProto.chartData.length > 0
      let metricConfig: ElementContainerConfig
      if (hasChart) {
        metricConfig = metricProto.elevated
          ? ElementContainerConfig.LARGE_OVERFLOW_VISIBLE
          : ElementContainerConfig.LARGE_ELEMENT
      } else {
        metricConfig = getChartlessMetricConfig(
          metricProto.elevated,
          isInSingleLineRow
        )
      }
      return (
        <ElementContainer node={node} config={metricConfig} isStale={isStale}>
          <Metric element={metricProto} {...elementProps} />
        </ElementContainer>
      )
    }

    case "html":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <Html element={node.element.html as HtmlProto} {...elementProps} />
        </ElementContainer>
      )

    case "pageLink": {
      const pageLinkProto = node.element.pageLink as PageLinkProto
      const isDisabled = widgetProps.disabled || pageLinkProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <PageLink
            element={pageLinkProto}
            disabled={isDisabled}
            {...elementProps}
          />
        </ElementContainer>
      )
    }

    case "progress":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.MEDIUM_ELEMENT}
          isStale={isStale}
        >
          <Progress
            element={node.element.progress as ProgressProto}
            {...elementProps}
          />
        </ElementContainer>
      )

    case "skeleton": {
      const skeletonProto = node.element.skeleton as SkeletonProto
      // AppSkeleton (internal full-page loading) uses FULL_WIDTH to fill the app container.
      // Regular st.skeleton() uses LARGE_ELEMENT which respects the layout config's
      // widthConfig and heightConfig from the public API.
      const isAppSkeleton =
        skeletonProto.style === SkeletonProto.SkeletonStyle.APP
      return (
        <ElementContainer
          node={node}
          config={
            isAppSkeleton
              ? ElementContainerConfig.FULL_WIDTH
              : ElementContainerConfig.LARGE_ELEMENT
          }
          isStale={isStale}
        >
          {isAppSkeleton ? (
            <AppSkeleton />
          ) : (
            <Skeleton heightConfig={node.element.heightConfig} />
          )}
        </ElementContainer>
      )
    }

    case "snow":
      // Specifically use node.scriptRunId vs. scriptRunId from context
      // See issue #10961: https://github.com/streamlit/streamlit/issues/10961
      return hideIfStale(
        isStale,
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <Snow scriptRunId={node.scriptRunId} />
        </ElementContainer>
      )

    case "space":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <StyledSpace className="stSpace" data-testid="stSpace" />
        </ElementContainer>
      )

    case "spinner":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <Spinner
            element={node.element.spinner as SpinnerProto}
            {...elementProps}
          />
        </ElementContainer>
      )

    case "text":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <TextElement
            element={node.element.text as TextProto}
            {...elementProps}
          />
        </ElementContainer>
      )

    case "video":
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_ELEMENT}
          isStale={isStale}
        >
          <Video
            element={node.element.video as VideoProto}
            endpoints={props.endpoints}
            {...elementProps}
            elementMgr={props.widgetMgr}
          />
        </ElementContainer>
      )

    // Events:
    case "toast": {
      const toastProto = node.element.toast as ToastProto
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <Toast
            // Keyed by scriptRunId so the toast remounts on each run, while
            // msg.toast() updates within a run reach the same instance.
            key={node.scriptRunId}
            element={toastProto}
            // The delta path is a stable per-position identity. Toast uses it
            // to keep a still-visible toast with identical content, or replace
            // it when the content changed.
            toastId={node.metadata.deltaPath.join("-")}
            {...elementProps}
          />
        </ElementContainer>
      )
    }

    // Widgets:
    case "dataframe": {
      const dataframeProto = node.element.dataframe as DataframeProto
      widgetProps.disabled = widgetProps.disabled || dataframeProto.disabled

      // Resizable dataframes measure parent container width for the resize feature.
      // Parent needs defined width (not fit-content) for measurement to work.
      // Only needed in root where resize is enabled; disabled in nested containers.
      const needsFullWidth =
        node.element.widthConfig?.useContent === true && isInRoot
      // Size the container to a pixel-height grid so a drag moves elements
      // below it instead of painting over them or leaving a gap. LazyDataFrame
      // holds the pixel height while its chunk loads. Horizontal layouts keep
      // the pixel height because the drag handle is disabled there.
      const followGridHeightOverrides =
        node.element.heightConfig?.pixelHeight && !isInHorizontalLayout
          ? { height: "auto", flex: "" }
          : undefined
      const config = needsFullWidth
        ? new ElementContainerConfig({
            minStretchWidth: MinStretchWidth.LARGE,
            styleOverrides: {
              overflow: "visible",
              width: "100%",
              ...followGridHeightOverrides,
            },
            printLayout: PrintLayout.FIXED_WIDTH,
          })
        : ElementContainerConfig.LARGE_OVERFLOW_VISIBLE.with({
            printLayout: PrintLayout.FIXED_WIDTH,
            styleOverrides: followGridHeightOverrides,
          })

      return (
        <ElementContainer node={node} config={config} isStale={isStale}>
          <LazyDataFrame
            // Arrow dataframe can be used as a widget (data_editor) or
            // an element (dataframe). We only want to set the key in case of
            // it being used as a widget. For the non-widget usage, the id will
            // be undefined.
            key={dataframeProto.id || undefined}
            element={dataframeProto}
            elementHash={node.elementHash}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "vegaLiteChart": {
      const vegaLiteProto = node.element.vegaLiteChart as VegaLiteChartProto

      // VegaLite charts with embedded dataframes need a defined parent width
      // (not fit-content) for proper measurement and rendering due to the resize feature.
      // Resize is disabled in nested containers, so this is only necessary in the root container.
      const needsFullWidth =
        node.element.widthConfig?.useContent === true && isInRoot
      // TODO (lawilby): See if we can remove this once the new width style is implemented for all of the vega charts.
      const needsFlex = isInHorizontalLayout && !node.element.widthConfig
      const config =
        needsFullWidth || needsFlex
          ? new ElementContainerConfig({
              minStretchWidth: MinStretchWidth.LARGE,
              styleOverrides: {
                overflow: "visible",
                ...(needsFullWidth && { width: "100%" }),
                ...(needsFlex && { flex: "1 1 14rem" }),
              },
              printLayout: PrintLayout.GRAPHIC,
            })
          : CHART_CONFIG

      return (
        <ElementContainer node={node} config={config} isStale={isStale}>
          <ArrowVegaLiteChart
            element={vegaLiteProto}
            elementHash={node.elementHash}
            // Vega-lite chart can be used as a widget (when selections are activated) or
            // an element. We only want to set the key in case of it being used as a widget
            // since otherwise it might break some apps that show the same charts multiple times.
            // So we only compute an element ID if it's a widget, otherwise its an empty string.
            key={vegaLiteProto.id || undefined}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "audioInput": {
      const audioInputProto = node.element.audioInput as AudioInputProto
      widgetProps.disabled = widgetProps.disabled || audioInputProto.disabled

      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_ELEMENT}
          isStale={isStale}
        >
          <AudioInput
            key={audioInputProto.id}
            uploadClient={props.uploadClient}
            element={audioInputProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "button": {
      const buttonProto = node.element.button as ButtonProto
      widgetProps.disabled = widgetProps.disabled || buttonProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          {buttonProto.isFormSubmitter ? (
            // Eager so enter-to-submit follows the first-registered submit button.
            // Lazy + Suspense can mount an enabled secondary button first.
            <FormSubmitContent element={buttonProto} {...widgetProps} />
          ) : (
            <Button element={buttonProto} {...widgetProps} />
          )}
        </ElementContainer>
      )
    }

    case "buttonGroup": {
      const buttonGroupProto = node.element.buttonGroup as ButtonGroupProto
      widgetProps.disabled = widgetProps.disabled || buttonGroupProto.disabled

      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_ELEMENT}
          isStale={isStale}
        >
          <ButtonGroup
            key={buttonGroupProto.id}
            element={buttonGroupProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "downloadButton": {
      const downloadButtonProto = node.element
        .downloadButton as DownloadButtonProto
      widgetProps.disabled =
        widgetProps.disabled || downloadButtonProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <DownloadButton
            endpoints={props.endpoints}
            key={downloadButtonProto.id}
            element={downloadButtonProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "feedback": {
      const feedbackProto = node.element.feedback as FeedbackProto
      widgetProps.disabled = widgetProps.disabled || feedbackProto.disabled

      // Feedback uses borderless button group style, should shrink to content size
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.FIT_CONTENT_ELEMENT}
          isStale={isStale}
        >
          <Feedback
            key={feedbackProto.id}
            element={feedbackProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "pagination": {
      const paginationProto = node.element.pagination as PaginationProto
      widgetProps.disabled = widgetProps.disabled || paginationProto.disabled

      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.FULL_WIDTH}
          isStale={isStale}
        >
          <Pagination
            key={paginationProto.id}
            element={paginationProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "cameraInput": {
      const cameraInputProto = node.element.cameraInput as CameraInputProto
      widgetProps.disabled = widgetProps.disabled || cameraInputProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_ELEMENT}
          isStale={isStale}
        >
          <CameraInput
            key={cameraInputProto.id}
            element={cameraInputProto}
            uploadClient={props.uploadClient}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "chatInput": {
      const chatInputProto = node.element.chatInput as ChatInputProto
      widgetProps.disabled = widgetProps.disabled || chatInputProto.disabled

      // Height configuration for chat input (same pattern as textArea):
      // - stretch: fills parent (100% height), flex allows grow/shrink with 8rem min.
      //   In horizontal layouts, the default layout styles stretch it to the row.
      // - pixel: container allows expansion, inner component handles height
      // - content (default): auto-expand with text
      const heightConfig = node.element.heightConfig
      const chatInputConfig = new ElementContainerConfig({
        minStretchWidth: MinStretchWidth.MEDIUM,
        styleOverrides:
          heightConfig?.useStretch === true
            ? isInHorizontalLayout
              ? undefined
              : { height: "100%", flex: "1 1 8rem" }
            : heightConfig?.pixelHeight
              ? {
                  height: "auto",
                  overflow: "visible",
                  ...(isInHorizontalLayout ? {} : { flex: "" }),
                }
              : undefined,
      })

      return (
        <ElementContainer
          node={node}
          config={chatInputConfig}
          isStale={isStale}
        >
          <ChatInput
            key={chatInputProto.id}
            element={chatInputProto}
            uploadClient={props.uploadClient}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "checkbox": {
      const checkboxProto = node.element.checkbox as CheckboxProto
      widgetProps.disabled = widgetProps.disabled || checkboxProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <Checkbox
            key={checkboxProto.id}
            element={checkboxProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "colorPicker": {
      const colorPickerProto = node.element.colorPicker as ColorPickerProto
      widgetProps.disabled = widgetProps.disabled || colorPickerProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <ColorPicker
            key={colorPickerProto.id}
            element={colorPickerProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }
    case "componentInstance":
      // Because of how width is handled for custom components, we need the
      // element wrapper to be full width.
      return (
        <ElementContainer
          node={node}
          config={
            isInSingleLineRow
              ? SINGLE_LINE_ROW_COMPONENT_CONFIG
              : ElementContainerConfig.FULL_WIDTH
          }
          isStale={isStale}
        >
          <ComponentInstance
            element={node.element.componentInstance as ComponentInstanceProto}
            {...widgetProps}
          />
        </ElementContainer>
      )

    case "dateInput": {
      const dateInputProto = node.element.dateInput as DateInputProto
      widgetProps.disabled = widgetProps.disabled || dateInputProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.MEDIUM_ELEMENT}
          isStale={isStale}
        >
          <DateInput
            key={dateInputProto.id}
            element={dateInputProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "fileUploader": {
      const fileUploaderProto = node.element.fileUploader as FileUploaderProto
      widgetProps.disabled = widgetProps.disabled || fileUploaderProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_ELEMENT}
          isStale={isStale}
        >
          <FileUploader
            key={fileUploaderProto.id}
            element={fileUploaderProto}
            uploadClient={props.uploadClient}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "linkButton": {
      const linkButtonProto = node.element.linkButton as LinkButtonProto
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <LinkButton
            element={linkButtonProto}
            widgetMgr={props.widgetMgr}
            fragmentId={node.fragmentId}
          />
        </ElementContainer>
      )
    }

    case "multiselect": {
      const multiSelectProto = node.element.multiselect as MultiSelectProto
      widgetProps.disabled = widgetProps.disabled || multiSelectProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.MEDIUM_ELEMENT}
          isStale={isStale}
        >
          <Multiselect
            key={multiSelectProto.id}
            element={multiSelectProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "menuButton": {
      const menuButtonProto = node.element.menuButton as MenuButtonProto
      widgetProps.disabled = widgetProps.disabled || menuButtonProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <MenuButton element={menuButtonProto} {...widgetProps} />
        </ElementContainer>
      )
    }

    case "numberInput": {
      const numberInputProto = node.element.numberInput as NumberInputProto
      widgetProps.disabled = widgetProps.disabled || numberInputProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.MEDIUM_ELEMENT}
          isStale={isStale}
        >
          <NumberInput
            key={numberInputProto.id}
            element={numberInputProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "echartsChart": {
      const echartsProto = node.element.echartsChart as EChartsChartProto
      return (
        <ElementContainer
          node={node}
          // Use overflow-visible (like other charts) so the hover toolbar, which
          // floats above the chart, and tooltips aren't clipped by the
          // overflow:auto that a pixel `height` otherwise applies.
          config={CHART_CONFIG}
          isStale={isStale}
        >
          <EChartsChart
            // An ECharts chart only has an id when selections are activated or
            // the user gave it a key. An unkeyed display-only chart has none,
            // so it falls back to positional identity like other elements.
            key={echartsProto.id || undefined}
            element={echartsProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "plotlyChart": {
      const plotlyProto = node.element.plotlyChart as PlotlyChartProto
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.LARGE_ELEMENT.with({
            printLayout: PrintLayout.GRAPHIC,
          })}
          isStale={isStale}
        >
          <PlotlyChart
            key={plotlyProto.id}
            element={plotlyProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "radio": {
      const radioProto = node.element.radio as RadioProto
      widgetProps.disabled = widgetProps.disabled || radioProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.MEDIUM_ELEMENT}
          isStale={isStale}
        >
          <Radio key={radioProto.id} element={radioProto} {...widgetProps} />
        </ElementContainer>
      )
    }

    case "selectbox": {
      const selectboxProto = node.element.selectbox as SelectboxProto
      widgetProps.disabled = widgetProps.disabled || selectboxProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.MEDIUM_ELEMENT}
          isStale={isStale}
        >
          <Selectbox
            key={selectboxProto.id}
            element={selectboxProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "slider": {
      const sliderProto = node.element.slider as SliderProto
      widgetProps.disabled = widgetProps.disabled || sliderProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.MEDIUM_ELEMENT}
          isStale={isStale}
        >
          <Slider
            key={sliderProto.id}
            element={sliderProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "textArea": {
      const textAreaProto = node.element.textArea as TextAreaProto
      widgetProps.disabled = widgetProps.disabled || textAreaProto.disabled

      // The st.text_area element has a legacy implementation where the height
      // is measuring only the input box so the pixel height must be set in the element
      // and the container must be allowed to expand. Additionally, we don't want the
      // flex with height to be set on the element container. In horizontal
      // layouts, the default layout styles stretch a stretch-height text area
      // to the row.
      const useStretchHeight = node.element.heightConfig?.useStretch === true
      const config = new ElementContainerConfig({
        minStretchWidth: MinStretchWidth.MEDIUM,
        styleOverrides: useStretchHeight
          ? isInHorizontalLayout
            ? undefined
            : { height: "100%", flex: "1 1 8rem" }
          : // Content height text area in vertical layout cannot have flex.
            { height: "auto", ...(isInHorizontalLayout ? {} : { flex: "" }) },
      })

      return (
        <ElementContainer node={node} config={config} isStale={isStale}>
          <TextArea
            key={textAreaProto.id}
            element={textAreaProto}
            outerElement={node.element}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "textInput": {
      const textInputProto = node.element.textInput as TextInputProto
      widgetProps.disabled = widgetProps.disabled || textInputProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.MEDIUM_ELEMENT}
          isStale={isStale}
        >
          <TextInput
            key={textInputProto.id}
            element={textInputProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "dateTimeInput": {
      const dateTimeInputProto = node.element
        .dateTimeInput as DateTimeInputProto
      widgetProps.disabled =
        widgetProps.disabled || dateTimeInputProto.disabled
      return (
        <ElementContainer
          node={node}
          // In a single-line row, the 8rem of other inputs would cut off the
          // date and time. Elsewhere, fit-content would let the input overflow
          // a narrow content-width container.
          config={
            isInSingleLineRow
              ? ElementContainerConfig.FIT_CONTENT_ELEMENT
              : ElementContainerConfig.DEFAULT
          }
          isStale={isStale}
        >
          <DateTimeInput
            key={dateTimeInputProto.id}
            element={dateTimeInputProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "timeInput": {
      const timeInputProto = node.element.timeInput as TimeInputProto
      widgetProps.disabled = widgetProps.disabled || timeInputProto.disabled
      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.MEDIUM_ELEMENT}
          isStale={isStale}
        >
          <TimeInput
            key={timeInputProto.id}
            element={timeInputProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }

    case "bidiComponent": {
      const bidiComponentProto = node.element
        .bidiComponent as BidiComponentProto

      return (
        <ElementContainer
          node={node}
          config={ElementContainerConfig.DEFAULT}
          isStale={isStale}
        >
          <BidiComponent
            key={bidiComponentProto.id}
            element={bidiComponentProto}
            {...widgetProps}
          />
        </ElementContainer>
      )
    }
    default:
      throw new Error(`Unrecognized Element type ${node.element.type}`)
  }
}

// Render ElementNodes (i.e. leaf nodes) wrapped in Maybe for conditional rendering.
const ElementNodeRenderer = (
  props: ElementNodeRendererProps
): ReactElement => {
  const { scriptRunState, scriptRunId, fragmentIdsThisRun } =
    useContext(ScriptRunContext)
  const { node } = props

  const elementType = node.element.type ?? ""

  const enable = shouldComponentBeEnabled(elementType, scriptRunState)
  const isStale = isComponentStale(
    enable,
    node,
    scriptRunState,
    scriptRunId,
    fragmentIdsThisRun
  )

  // TODO: It would be great if we could return an empty fragment if isHidden is true, to keep the
  // DOM clean. But this would require the keys passed to ElementNodeRenderer at Block.tsx to be a
  // stable hash of some sort.
  return (
    <RetainedElementContext.Provider value={props.isRetained === true}>
      <Maybe enable={enable}>
        <RawElementNodeRenderer {...props} isStale={isStale} />
      </Maybe>
    </RetainedElementContext.Provider>
  )
}

export default ElementNodeRenderer
