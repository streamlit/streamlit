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

import { useCallback, useRef } from "react"

import { STICKY_BOTTOM_HEIGHT_PROPERTY } from "./styled-components"

/**
 * Publishes the height of the sticky bottom container as a CSS custom
 * property on its parent, the main scroll container, so keyboard focus can
 * scroll widgets clear of the container.
 *
 * The height changes while the user types (a chat input grows) and `st.bottom`
 * can hold any elements, so it is measured instead of derived from the theme.
 * It is written straight to the DOM: tracking it in React state would rerender
 * the whole app view on every change.
 *
 * @returns A callback ref to attach to the sticky bottom container.
 */
export function useStickyBottomHeight(): (
  element: HTMLElement | null
) => void {
  const cleanupRef = useRef<(() => void) | null>(null)

  return useCallback((element: HTMLElement | null) => {
    cleanupRef.current?.()
    cleanupRef.current = null

    const scrollContainer = element?.parentElement
    if (!element || !scrollContainer) {
      return
    }

    const observer = new ResizeObserver(entries => {
      const height = entries[0]?.contentRect.height ?? 0
      scrollContainer.style.setProperty(
        STICKY_BOTTOM_HEIGHT_PROPERTY,
        `${height}px`
      )
    })
    observer.observe(element)

    cleanupRef.current = () => {
      observer.disconnect()
      scrollContainer.style.removeProperty(STICKY_BOTTOM_HEIGHT_PROPERTY)
    }
  }, [])
}
