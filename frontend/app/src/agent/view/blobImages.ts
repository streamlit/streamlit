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

// The host's content security policy lets an image load from a `data:` URL but
// not from a `blob:` URL, and the app shows rendered SVG, such as a Mermaid
// diagram, as an `<img>` with a blob URL. A blob URL of an SVG gets a copy of
// its content as a `data:` URL, which an image that fails to load then takes.
const SVG_TYPE = "image/svg+xml"

const dataUrls = new Map<string, Promise<string>>()

async function swapSource(
  image: HTMLImageElement,
  dataUrl: Promise<string>
): Promise<void> {
  const failed = image.src
  try {
    const url = await dataUrl
    // The image may have moved on to another source by now.
    if (image.src === failed) {
      image.src = url
    }
  } catch {
    // The image stays as it is.
  }
}

export function loadBlobImagesAsDataUrls(): void {
  const createObjectURL = URL.createObjectURL.bind(URL)
  URL.createObjectURL = (object: Blob | MediaSource): string => {
    const url = createObjectURL(object)
    if (object instanceof Blob && object.type.startsWith(SVG_TYPE)) {
      dataUrls.set(
        url,
        object
          .text()
          .then(
            text =>
              `data:${SVG_TYPE};charset=utf-8,${encodeURIComponent(text)}`
          )
      )
    }
    return url
  }
  const revokeObjectURL = URL.revokeObjectURL.bind(URL)
  URL.revokeObjectURL = (url: string): void => {
    dataUrls.delete(url)
    revokeObjectURL(url)
  }

  document.addEventListener(
    "error",
    event => {
      const image = event.target
      if (!(image instanceof HTMLImageElement)) {
        return
      }
      const pending = dataUrls.get(image.src)
      if (pending !== undefined) {
        void swapSource(image, pending)
      }
    },
    // An image's error event does not bubble.
    true
  )
}
