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

import { fromEvent } from "file-selector"
import type { DropEvent } from "react-dropzone"

/** What a dropped item exposes, read while the drop event is dispatched. */
interface CapturedItem {
  entry: FileSystemEntry | null
  file: File | null
  handle: Promise<FileSystemHandle | null> | undefined
}

/**
 * react-dropzone `getFilesFromEvent` that keeps every file of a dropped
 * directory.
 *
 * file-selector walks dropped directories with the File System Access API
 * when the browser has it. Chromium silently skips blocklisted names during
 * that walk (for example `.ini` on Windows and `.url` everywhere). The Entry
 * API walk returns them but throws for some folders dragged from Windows
 * Explorer (https://github.com/react-dropzone/file-selector/issues/130).
 * So this walks drops that contain a directory with the Entry API first, and
 * falls back to the File System Access API only if that throws. Every other
 * event goes straight to file-selector.
 */
export function getFilesFromEvent(
  event: DropEvent | FileSystemFileHandle[]
): Promise<(File | DataTransferItem)[]> {
  const items = getDroppedFileItems(event)
  const entries = items.map(item =>
    typeof item.webkitGetAsEntry === "function"
      ? item.webkitGetAsEntry()
      : null
  )
  if (!entries.some(entry => entry?.isDirectory === true)) {
    return fromEvent(event)
  }

  // Chromium invalidates DataTransferItems once the drop handler returns, so
  // read everything either walk needs now.
  const captured = items.map((item, index): CapturedItem => ({
    entry: entries[index],
    file: item.getAsFile(),
    handle: getFileSystemHandle(item),
  }))

  return walkCapturedDrop(captured, { useFsAccessApi: false }).catch(
    (error: unknown) => {
      // Without a handle, the fallback would repeat the same Entry API walk.
      if (!captured.some(({ handle }) => handle !== undefined)) {
        throw error
      }
      return walkCapturedDrop(captured, { useFsAccessApi: true })
    }
  )
}

/** Returns the file items of a drop event, or an empty list for any other event. */
function getDroppedFileItems(
  event: DropEvent | FileSystemFileHandle[]
): DataTransferItem[] {
  if (
    Array.isArray(event) ||
    event.type !== "drop" ||
    !("dataTransfer" in event) ||
    !event.dataTransfer
  ) {
    return []
  }
  return Array.from(event.dataTransfer.items).filter(
    item => item.kind === "file"
  )
}

/**
 * Starts resolving the item's File System Access handle. Skips the call
 * outside secure contexts, as file-selector does, because it has crashed
 * Chrome there.
 */
function getFileSystemHandle(
  item: DataTransferItem
): Promise<FileSystemHandle | null> | undefined {
  const { getAsFileSystemHandle } = item as DataTransferItem & {
    getAsFileSystemHandle?: () => Promise<FileSystemHandle | null>
  }
  if (!globalThis.isSecureContext || !getAsFileSystemHandle) {
    return undefined
  }
  const handle = getAsFileSystemHandle.call(item)
  // Only the fallback awaits the handle, so a rejection would otherwise be
  // reported as unhandled after a successful Entry API walk.
  void handle.catch(() => null)
  return handle
}

/**
 * Walks the captured drop with file-selector. With `useFsAccessApi` false,
 * the stand-in drop event hides the handles, so file-selector uses the Entry
 * API; with it true, file-selector uses the File System Access API.
 */
function walkCapturedDrop(
  captured: CapturedItem[],
  { useFsAccessApi }: { useFsAccessApi: boolean }
): Promise<(File | DataTransferItem)[]> {
  return fromEvent({
    type: "drop",
    dataTransfer: {
      items: captured.map(({ entry, file, handle }) => {
        // file-selector defines non-configurable properties on each File it
        // returns, so each walk needs its own copy of a dropped file.
        const walkFile =
          file &&
          new File([file], file.name, {
            type: file.type,
            lastModified: file.lastModified,
          })
        return {
          kind: "file",
          webkitGetAsEntry: () => entry,
          getAsFile: () => walkFile,
          getAsFileSystemHandle: () => (useFsAccessApi ? handle : undefined),
        }
      }),
    },
  })
}
