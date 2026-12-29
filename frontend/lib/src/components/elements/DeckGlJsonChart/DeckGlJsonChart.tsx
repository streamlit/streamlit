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
  type FC,
  memo,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react"

import "./patchLumaCanvasContext"

import type { LayersList, PickingInfo } from "@deck.gl/core"
import { DeckGL } from "@deck.gl/react"
import { Close } from "@emotion-icons/material-outlined"
import { registerLoaders } from "@loaders.gl/core"
import { CSVLoader } from "@loaders.gl/csv"
import { GLTFLoader } from "@loaders.gl/gltf"
import { MapContext, NavigationControl, StaticMap } from "react-map-gl"

import { DeckGlJsonChart as DeckGlJsonChartProto } from "@streamlit/protobuf"
import { isNullOrEmptyString } from "@streamlit/utils"

import {
  FlexContext,
  hasStretchHeightFallback,
} from "~lib/components/core/Layout/FlexContext"
import { LibConfigContext } from "~lib/components/core/LibConfigContext"
import { ElementFullscreenContext } from "~lib/components/shared/ElementFullscreen/ElementFullscreenContext"
import withFullScreenWrapper from "~lib/components/shared/FullScreenWrapper/withFullScreenWrapper"
import Toolbar, { ToolbarAction } from "~lib/components/shared/Toolbar/Toolbar"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import { useRequiredContext } from "~lib/hooks/useRequiredContext"
import { hasLightBackgroundColor } from "~lib/theme/getColors"
import { assertNever } from "~lib/util/assertNever"

import { MapBoxCss } from "./MapBoxCss"
import { resolveMapStyle } from "./mapStyleOverride"
import {
  StyledDeckGlChart,
  StyledMapContainer,
  StyledNavigationControlContainer,
} from "./styled-components"
import type { DeckGlElementState, DeckGLProps } from "./types"
import { EMPTY_STATE, useDeckGl } from "./useDeckGl"
import { shouldShowBasemap } from "./utils/mapShell"

// CSV/GLTF loaders must be registered globally so pydeck JSON layers can
// resolve those types. loaders.gl marks registerLoaders deprecated in favor of
// per-call loader lists, which pydeck JSON does not provide.
// eslint-disable-next-line @typescript-eslint/no-deprecated -- see comment above
registerLoaders([CSVLoader, GLTFLoader])

const EMPTY_SELECTION = EMPTY_STATE.selection

const EMPTY_LAYERS: LayersList = []

export const DeckGlJsonChart: FC<DeckGLProps> = props => {
  const {
    disabled = false,
    disableFullscreenMode,
    element,
    fragmentId,
    heightConfig,
    widgetMgr,
    widthConfig,
  } = props
  const { mapboxToken: contextMapboxToken } = useContext(LibConfigContext)
  const theme = useEmotionTheme()
  const {
    expanded: isFullScreen,
    expand,
    collapse,
  } = useRequiredContext(ElementFullscreenContext)

  const isStretchHeight = heightConfig?.useStretch === true
  const flexContext = useContext(FlexContext)
  // The fullscreen frame centers its content, so on a short screen the default
  // map height would push the top of the map out of reach.
  const hasFallbackHeight =
    !isFullScreen && hasStretchHeightFallback(flexContext)

  const {
    createTooltip,
    data: selection,
    deck,
    hasActiveSelection,
    isSelectionModeActivated,
    onViewStateChange,
    selectionMode,
    setSelection,
    viewState,
  } = useDeckGl({
    element,
    fragmentId,
    isLightTheme: hasLightBackgroundColor(theme),
    theme,
    widgetMgr,
    widthConfig,
  })

  const mapboxToken = element.mapboxToken || contextMapboxToken
  const usesMapbox =
    deck.mapProvider === "mapbox" || deck.mapStyle?.includes("mapbox") === true
  const showBasemap = useMemo(
    () =>
      shouldShowBasemap({
        views: deck.views,
        mapStyle: deck.mapStyle,
      }),
    [deck.views, deck.mapStyle]
  )

  const [isInitialized, setIsInitialized] = useState(false)

  useEffect(() => {
    // HACK: Load layers a little after loading the map, to hack around a bug
    // where HexagonLayers were not drawing on first load but did load when the
    // script got re-executed.
    setIsInitialized(true)
  }, [])

  const handleClick = useCallback(
    (info: PickingInfo) => {
      if (selectionMode === undefined) {
        // Safety check
        return
      }

      const { index, object } = info

      const layerId = `${info.layer?.id ?? null}`
      const currState = selection
      /** true if a user clicked outside of any layer */
      const isResetClick = index === -1

      const getSelection = (): DeckGlElementState["selection"] => {
        if (isResetClick) {
          return EMPTY_SELECTION
        }

        switch (selectionMode) {
          case DeckGlJsonChartProto.SelectionMode.SINGLE_OBJECT: {
            if (currState.selection.indices[layerId]?.[0] === index) {
              // Unselect the index
              return EMPTY_SELECTION
            }

            return {
              indices: { [`${layerId}`]: [index] },
              objects: { [`${layerId}`]: [object] },
            }
          }
          case DeckGlJsonChartProto.SelectionMode.MULTI_OBJECT: {
            const selectionMap: Map<number, unknown> = new Map(
              ((): [number, unknown][] => {
                const indices = currState.selection.indices[layerId] ?? []

                return indices.map((currIndex, i) => [
                  currIndex,
                  currState.selection.objects[layerId]?.[i],
                ])
              })()
            )

            if (selectionMap.has(index)) {
              // Unselect an existing index
              selectionMap.delete(index)
            } else {
              // Add the newly selected index
              selectionMap.set(index, object)
            }

            if (selectionMap.size === 0) {
              // If the layer has nothing selected, remove the layer from the returned value
              const { [layerId]: _, ...restIndices } =
                currState.selection.indices
              const { [layerId]: __, ...restObjects } =
                currState.selection.objects

              return {
                indices: restIndices,
                objects: restObjects,
              }
            }

            return {
              indices: {
                ...currState.selection.indices,
                [`${layerId}`]: Array.from(selectionMap.keys()),
              },
              objects: {
                ...currState.selection.objects,
                [`${layerId}`]: Array.from(selectionMap.values()),
              },
            }
          }
          default:
            assertNever(selectionMode)
            throw new Error("Invalid selection mode")
        }
      }

      const newSelection = getSelection()

      if (
        JSON.stringify(newSelection) === JSON.stringify(currState.selection)
      ) {
        // If the new selection is the same as the current selection, do
        // nothing, and do not trigger a re-run
        return
      }

      setSelection({
        fromUser: true,
        value: { selection: newSelection },
      })
    },
    [selectionMode, selection, setSelection]
  )

  const handleClearSelectionClick = useCallback(() => {
    setSelection({
      value: { selection: EMPTY_SELECTION },
      fromUser: true,
    })
  }, [setSelection])

  // Name the chart only when alt is non-blank. Pair aria-label with
  // role="figure" so the name is exposed on this generic div without
  // role="img", which would make the toolbar and Mapbox controls presentational.
  const trimmedAlt = element.alt?.trim()
  const accessibleName = isNullOrEmptyString(trimmedAlt)
    ? undefined
    : trimmedAlt

  return (
    <StyledDeckGlChart
      className="stDeckGlJsonChart"
      data-testid="stDeckGlJsonChart"
      isStretchHeight={isStretchHeight}
      hasFallbackHeight={hasFallbackHeight}
      role={accessibleName !== undefined ? "figure" : undefined}
      aria-label={accessibleName}
    >
      {usesMapbox ? <MapBoxCss /> : null}
      <Toolbar
        isFullScreen={isFullScreen}
        disableFullscreenMode={disableFullscreenMode}
        onExpand={expand}
        onCollapse={collapse}
        target={StyledDeckGlChart}
        locked={hasActiveSelection && !disabled ? true : undefined}
        labelContext={accessibleName}
      >
        {hasActiveSelection && !disabled && (
          <ToolbarAction
            label="Clear selection"
            onClick={handleClearSelectionClick}
            icon={Close}
            labelContext={accessibleName}
          />
        )}
      </Toolbar>
      {/* Only render the DeckGL component if the viewState is not null,
      or else we'll get a runtime assertion error from deck.gl and the map will not render. */}
      {viewState && (
        <StyledMapContainer>
          <DeckGL
            viewState={viewState}
            onViewStateChange={onViewStateChange}
            layers={isInitialized ? deck.layers : EMPTY_LAYERS}
            getTooltip={createTooltip}
            // @ts-expect-error There is a type mismatch due to our versions of the libraries
            ContextProvider={MapContext.Provider}
            parameters={deck.parameters}
            views={deck.views}
            // Deck copies a truthy controller onto views[0]; skip if views exist.
            controller={!deck.views}
            onClick={
              isSelectionModeActivated && !disabled ? handleClick : undefined
            }
          >
            {showBasemap && (
              <>
                <StaticMap
                  mapStyle={
                    // eslint-disable-next-line @typescript-eslint/strict-boolean-expressions -- null or empty styles from pydeck JSON pass through unchanged
                    deck.mapStyle &&
                    resolveMapStyle(
                      typeof deck.mapStyle === "string"
                        ? deck.mapStyle
                        : deck.mapStyle[0],
                      deck.cartoKey
                    )
                  }
                  mapboxApiAccessToken={mapboxToken}
                />
                <StyledNavigationControlContainer data-testid="stDeckGlJsonChartZoomButton">
                  <NavigationControl showCompass={false} />
                </StyledNavigationControlContainer>
              </>
            )}
          </DeckGL>
        </StyledMapContainer>
      )}
    </StyledDeckGlChart>
  )
}

const DeckGlJsonChartWrapped = withFullScreenWrapper(DeckGlJsonChart)
export default memo(DeckGlJsonChartWrapped)
