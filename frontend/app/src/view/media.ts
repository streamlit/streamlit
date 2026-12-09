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

import { type McpViewHost, VIEW_BASE_URI } from "@streamlit/connection"

// The app's media elements name their files by URLs on the base the view gives
// the app, where nothing is served. The host's content security policy lets
// media load from a `data:` URL, so the view reads each file through the
// `view_asset` tool and gives the element a `data:` URL with its content.
const MEDIA_PREFIX = new URL("/media/", VIEW_BASE_URI).href

// The images of the app's own interface, such as the balloons, are files of
// the view's build instead.
const ASSET_PREFIX = new URL("/asset/", VIEW_BASE_URI).href

// The attribute of each element that can name a media file.
const MEDIA_ATTRIBUTES: Record<string, readonly string[]> = {
  IMG: ["src"],
  AUDIO: ["src"],
  VIDEO: ["src", "poster"],
  SOURCE: ["src"],
  TRACK: ["src"],
}

interface MediaPart {
  mime_type: string
  parts: number
  data: string
}

async function readMedia(host: McpViewHost, url: string): Promise<string> {
  // A file of the app belongs to the session; a file of the build does not.
  const target = url.startsWith(ASSET_PREFIX)
    ? { name: url.slice(ASSET_PREFIX.length) }
    : { name: url, session_id: await host.sessionId }
  const fetchPart = async (part: number): Promise<MediaPart> =>
    (await host.callTool("view_asset", { ...target, part })) as MediaPart
  const first = await fetchPart(0)
  const rest = await Promise.all(
    Array.from({ length: first.parts - 1 }, (_, index) => fetchPart(index + 1))
  )
  const data = [first, ...rest].map(part => part.data).join("")
  return `data:${first.mime_type};base64,${data}`
}

/**
 * Gives each element that names a media file of the app, or an image of the
 * view's build, a `data:` URL with the file's content, as the element appears
 * or changes.
 */
export function loadMediaThroughHost(host: McpViewHost): void {
  const loaded = new Map<string, Promise<string>>()

  const load = (url: string): Promise<string> => {
    let pending = loaded.get(url)
    if (pending === undefined) {
      pending = readMedia(host, url)
      loaded.set(url, pending)
      // A failed read is tried again the next time an element asks.
      pending.catch(() => loaded.delete(url))
    }
    return pending
  }

  const swapSource = async (
    element: Element,
    attribute: string,
    url: string
  ): Promise<void> => {
    const dataUrl = await load(url)
    // The element may have moved on to another file by now.
    if (element.getAttribute(attribute) !== url) {
      return
    }
    element.setAttribute(attribute, dataUrl)
    // A media element picks its source again when asked to load.
    const parent = element.parentElement
    if (
      element instanceof HTMLSourceElement &&
      parent instanceof HTMLMediaElement
    ) {
      parent.load()
    }
  }

  const adopt = (element: Element): void => {
    for (const attribute of MEDIA_ATTRIBUTES[element.tagName] ?? []) {
      const url = element.getAttribute(attribute)
      if (
        url !== null &&
        (url.startsWith(MEDIA_PREFIX) || url.startsWith(ASSET_PREFIX))
      ) {
        swapSource(element, attribute, url).catch(() => undefined)
      }
    }
  }

  const adoptTree = (root: Element): void => {
    adopt(root)
    root.querySelectorAll("[src], [poster]").forEach(adopt)
  }

  new MutationObserver(records => {
    for (const record of records) {
      if (record.type === "attributes") {
        adopt(record.target as Element)
      }
      record.addedNodes.forEach(node => {
        if (node instanceof Element) {
          adoptTree(node)
        }
      })
    }
  }).observe(document.documentElement, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["src", "poster"],
  })
  adoptTree(document.documentElement)
}
