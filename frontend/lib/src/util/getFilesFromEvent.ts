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
 * So drops that contain a directory are walked with the Entry API first, and
 * with the File System Access API only if that throws. Every other event goes
 * straight to file-selector.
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

  return walkCapturedDrop(captured, false).catch(() =>
    walkCapturedDrop(captured, true)
  )
}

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
 * Starts resolving the item's File System Access handle. Skipped outside
 * secure contexts, as file-selector does, because the call has crashed Chrome
 * there.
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
  return getAsFileSystemHandle.call(item)
}

/**
 * Runs file-selector over a stand-in for the original drop event, built from
 * the captured values. Without a File System Access handle, file-selector
 * walks directories with the Entry API.
 */
function walkCapturedDrop(
  captured: CapturedItem[],
  useFsAccessApi: boolean
): Promise<(File | DataTransferItem)[]> {
  return fromEvent({
    type: "drop",
    dataTransfer: {
      items: captured.map(({ entry, file, handle }) => ({
        kind: "file",
        webkitGetAsEntry: () => entry,
        getAsFile: () => file,
        getAsFileSystemHandle: () => (useFsAccessApi ? handle : undefined),
      })),
    },
  })
}
