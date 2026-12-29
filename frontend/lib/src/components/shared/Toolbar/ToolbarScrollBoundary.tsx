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
  type ReactElement,
  type ReactNode,
  type RefObject,
  useContext,
  useEffect,
  useState,
} from "react"

import { ToolbarBesideBoundaryContext } from "./BesideToolbar"
import { ToolbarBesideContext } from "./Toolbar"

export interface ToolbarScrollBoundaryProps {
  /**
   * Whether the container scrolls vertically when its content overflows, even
   * if the content currently fits.
   */
  isScrollable: boolean
  scrollContainerRef: RefObject<HTMLElement>
  children: ReactNode
}

/**
 * Wraps the content of a container that can scroll vertically. While it is
 * scrollable, element toolbars inside sit beside their element, because the
 * container would clip a toolbar floating above its first element. The toolbars
 * stay within the container's height and hide when their element scrolls out.
 *
 * Otherwise, the placement and boundary of an outer container apply.
 */
export function ToolbarScrollBoundary({
  isScrollable,
  scrollContainerRef,
  children,
}: ToolbarScrollBoundaryProps): ReactElement {
  const isParentBeside = useContext(ToolbarBesideContext)
  const parentBoundary = useContext(ToolbarBesideBoundaryContext)
  const [boundary, setBoundary] = useState<HTMLElement | null>(null)

  // The container is a parent of this component, so React sets its ref only
  // after this component's layout effects. A passive effect runs late enough.
  useEffect(() => {
    setBoundary(isScrollable ? scrollContainerRef.current : null)
  }, [isScrollable, scrollContainerRef])

  return (
    <ToolbarBesideContext.Provider value={isScrollable || isParentBeside}>
      <ToolbarBesideBoundaryContext.Provider
        value={isScrollable ? boundary : parentBoundary}
      >
        {children}
      </ToolbarBesideBoundaryContext.Provider>
    </ToolbarBesideContext.Provider>
  )
}
