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

/** A dropped folder: its files and subfolders. */
export interface MockFolder {
  name: string
  files: File[]
  folders?: MockFolder[]
}

interface MockDropOptions {
  /** Makes the Entry API walk fail, as it does for some Windows Explorer drops. */
  entryApiError?: Error
  /** Makes `getAsFileSystemHandle` reject. */
  fsAccessApiError?: Error
}

interface MockDrop {
  dataTransfer: DataTransfer
  /** Invalidates the dropped items, as Chromium does once the drop handler returns. */
  endDrop: () => void
}

/**
 * Stands in for Chromium's blocklist by omitting `.ini` files from the File
 * System Access walk, as Chromium does on Windows. The Entry API walk returns
 * them.
 */
const isOmittedIniFile = (name: string): boolean => name.endsWith(".ini")

/**
 * Browsers return a new `File` on every read. file-selector defines
 * non-configurable properties on each one, so reusing one instance makes the
 * second read throw `Cannot redefine property`.
 */
const readFile = (file: File): File =>
  new File([file], file.name, {
    type: file.type,
    lastModified: file.lastModified,
  })

const toFileEntry = (file: File, parentPath: string): object => ({
  isFile: true,
  isDirectory: false,
  name: file.name,
  fullPath: `${parentPath}/${file.name}`,
  file: (onSuccess: (file: File) => void) => onSuccess(readFile(file)),
})

const toDirectoryEntry = (
  folder: MockFolder,
  parentPath: string,
  error?: Error
): object => {
  const fullPath = `${parentPath}/${folder.name}`
  return {
    isFile: false,
    isDirectory: true,
    name: folder.name,
    fullPath,
    createReader: () => {
      const batches = [
        [
          ...folder.files.map(file => toFileEntry(file, fullPath)),
          ...(folder.folders ?? []).map(sub =>
            toDirectoryEntry(sub, fullPath)
          ),
        ],
        [],
      ]
      return {
        readEntries: (
          onSuccess: (entries: object[]) => void,
          onError: (error: Error) => void
        ) => {
          if (error) {
            onError(error)
          } else {
            onSuccess(batches.shift() ?? [])
          }
        },
      }
    },
  }
}

const toFileHandle = (file: File): object => ({
  kind: "file",
  name: file.name,
  getFile: () => Promise.resolve(readFile(file)),
})

const toDirectoryHandle = (folder: MockFolder): object => ({
  kind: "directory",
  name: folder.name,
  // file-selector reads this with `for await`, which accepts a sync iterator.
  values: () =>
    [
      ...folder.files
        .filter(file => !isOmittedIniFile(file.name))
        .map(toFileHandle),
      ...(folder.folders ?? []).map(toDirectoryHandle),
    ].values(),
})

/**
 * Builds the `DataTransfer` of a Chromium drop of files and folders, readable
 * with both the Entry API and the File System Access API.
 */
export function mockFolderDrop(
  sources: (File | MockFolder)[],
  { entryApiError, fsAccessApiError }: MockDropOptions = {}
): MockDrop {
  let isLive = true
  const items = sources.map(source => {
    const isFile = source instanceof File
    const entry = isFile
      ? toFileEntry(source, "")
      : toDirectoryEntry(source, "", entryApiError)
    const handle = isFile ? toFileHandle(source) : toDirectoryHandle(source)
    return {
      kind: "file",
      type: isFile ? source.type : "",
      webkitGetAsEntry: () => (isLive ? entry : null),
      getAsFile: () => (isLive && isFile ? readFile(source) : null),
      getAsFileSystemHandle: () =>
        fsAccessApiError
          ? Promise.reject(fsAccessApiError)
          : Promise.resolve(isLive ? handle : null),
    }
  })
  return {
    dataTransfer: {
      types: ["Files"],
      files: [],
      items,
    } as unknown as DataTransfer,
    endDrop: () => {
      isLive = false
    },
  }
}
