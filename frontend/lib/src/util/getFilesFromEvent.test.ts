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

import { type MockFolder, mockFolderDrop } from "~lib/mocks/folderDrop"

import { getFilesFromEvent } from "./getFilesFromEvent"

const makeFile = (name: string, type = "text/plain"): File =>
  new File(["content"], name, { type })

const CONFIG_FOLDER: MockFolder = {
  name: "config",
  files: [makeFile("settings.ini", ""), makeFile("notes.txt")],
  folders: [{ name: "nested", files: [makeFile("deep.ini", "")] }],
}

/** Drops `sources` the way react-dropzone does: one synchronous call per drop. */
const dropAndRead = (
  ...args: Parameters<typeof mockFolderDrop>
): Promise<(File | DataTransferItem)[]> => {
  const { dataTransfer, endDrop } = mockFolderDrop(...args)
  const files = getFilesFromEvent({ type: "drop", dataTransfer } as DragEvent)
  endDrop()
  return files
}

const URI_MALFORMED = new DOMException(
  "A URI supplied to the API was malformed.",
  "EncodingError"
)

const namesOf = (files: (File | DataTransferItem)[]): string[] =>
  files.map(file => (file as File).name).toSorted()

describe("getFilesFromEvent", () => {
  beforeEach(() => {
    vi.stubGlobal("isSecureContext", true)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("keeps files that the File System Access walk omits from a dropped folder", async () => {
    const files = await dropAndRead([CONFIG_FOLDER])

    expect(namesOf(files)).toEqual(["deep.ini", "notes.txt", "settings.ini"])
  })

  it("falls back to the File System Access walk when the Entry API walk fails", async () => {
    const files = await dropAndRead([CONFIG_FOLDER], {
      entryApiError: URI_MALFORMED,
    })

    // The fallback can only see what Chromium's File System Access walk
    // returns, so the blocklisted .ini files are absent.
    expect(namesOf(files)).toEqual(["notes.txt"])
  })

  it.each([
    {
      walk: "Entry API walk",
      entryApiError: undefined,
      expected: ["deep.ini", "notes.txt", "readme.txt", "settings.ini"],
    },
    {
      walk: "File System Access fallback",
      entryApiError: URI_MALFORMED,
      expected: ["notes.txt", "readme.txt"],
    },
  ])(
    "reads loose files dropped alongside a folder with the $walk",
    async ({ entryApiError, expected }) => {
      const files = await dropAndRead(
        [makeFile("readme.txt"), CONFIG_FOLDER],
        { entryApiError }
      )

      expect(namesOf(files)).toEqual(expected)
    }
  )

  it("rejects with the Entry API error, without walking again, when there is no handle to fall back to", async () => {
    vi.stubGlobal("isSecureContext", false)
    const entryApiError = new Error("walk failed")
    const { dataTransfer, endDrop } = mockFolderDrop([CONFIG_FOLDER], {
      entryApiError,
    })
    const folderEntry = dataTransfer.items[0].webkitGetAsEntry()
    const createReader = vi.spyOn(
      folderEntry as FileSystemDirectoryEntry,
      "createReader"
    )

    const files = getFilesFromEvent({
      type: "drop",
      dataTransfer,
    } as DragEvent)
    endDrop()

    await expect(files).rejects.toBe(entryApiError)
    expect(createReader).toHaveBeenCalledTimes(1)
  })

  it("does not report an unread handle rejection when the Entry API walk succeeds", async () => {
    const onUnhandledRejection = vi.fn()
    process.on("unhandledRejection", onUnhandledRejection)
    try {
      const files = await dropAndRead([CONFIG_FOLDER], {
        fsAccessApiError: new DOMException("Denied.", "NotAllowedError"),
      })
      // Node reports unhandled rejections after the current task.
      await new Promise(resolve => {
        setTimeout(resolve, 0)
      })

      expect(namesOf(files)).toEqual(["deep.ini", "notes.txt", "settings.ini"])
      expect(onUnhandledRejection).not.toHaveBeenCalled()
    } finally {
      process.off("unhandledRejection", onUnhandledRejection)
    }
  })

  it("skips .DS_Store and guesses a MIME type for typeless files", async () => {
    const files = await dropAndRead([
      {
        name: "docs",
        files: [makeFile(".DS_Store", ""), makeFile("guide.md", "")],
      },
    ])

    expect(files).toHaveLength(1)
    expect(files[0]).toMatchObject({ name: "guide.md", type: "text/markdown" })
  })

  it("passes a drop without folders straight to file-selector", async () => {
    const files = await dropAndRead([makeFile("settings.ini", "")])

    expect(namesOf(files)).toEqual(["settings.ini"])
  })

  it("returns the dragged items of a drag event without reading them", async () => {
    const { dataTransfer } = mockFolderDrop([CONFIG_FOLDER])

    const items = await getFilesFromEvent({
      type: "dragenter",
      dataTransfer,
    } as DragEvent)

    expect(items).toEqual(Array.from(dataTransfer.items))
    expect(items.some(item => item instanceof File)).toBe(false)
  })
})
