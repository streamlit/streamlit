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

import {
  act,
  createEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"

import {
  FileUploader as FileUploaderProto,
  FileUploaderState as FileUploaderStateProto,
  FileURLs as FileURLsProto,
  LabelVisibility as LabelVisibilityProto,
  UploadedFileInfo as UploadedFileInfoProto,
} from "@streamlit/protobuf"

import * as UseResizeObserver from "~lib/hooks/useResizeObserver"
import { render } from "~lib/test_util"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import FileUploader, { type Props } from "./FileUploader"

const createFile = (
  filename = "filename.txt",
  webkitRelativePath?: string,
  type = "text/plain"
): File => {
  const file = new File(["Text in a file!"], filename, {
    type,
    lastModified: 0,
  })
  if (webkitRelativePath !== undefined) {
    Object.defineProperty(file, "webkitRelativePath", {
      value: webkitRelativePath,
      writable: false,
    })
  }
  return file
}

// Firefox reports dropped directory entries as "application/x-moz-file",
// which react-dropzone accepts regardless of the `accept` setting.
const createMozFile = (path: string): File =>
  createFile(path, path, "application/x-moz-file")

/**
 * Dispatch a drag-and-drop of `files` onto a dropzone container. `userEvent.upload`
 * only targets `<input>` elements, so it cannot simulate drops on arbitrary dropzone
 * containers or multi-file selection on a non-multiple input — this helper builds the
 * drop event manually to exercise those paths.
 */
const dropFiles = (dropzone: HTMLElement, files: File[]): void => {
  const dropEvent = createEvent.drop(dropzone)
  Object.defineProperty(dropEvent, "dataTransfer", {
    value: {
      types: ["Files"],
      files,
      items: files.map(file => ({
        kind: "file",
        type: file.type,
        getAsFile: () => file,
      })),
    },
  })
  act(() => {
    dropzone.dispatchEvent(dropEvent)
  })
}

const buildFileUploaderStateProto = (
  fileUrlsArray: FileURLsProto.$Properties[]
): FileUploaderStateProto =>
  new FileUploaderStateProto({
    uploadedFileInfo: fileUrlsArray.map(
      fileUrls =>
        new UploadedFileInfoProto({
          fileId: fileUrls.fileId,
          fileUrls,
          name: fileUrls.fileId,
          size: 15,
        })
    ),
  })

const getProps = (
  elementProps: Partial<FileUploaderProto> = {},
  widgetProps: Partial<Props> = {}
): Props => {
  return {
    element: FileUploaderProto.create({
      id: "id",
      type: [],
      maxUploadSizeMb: 50,
      ...elementProps,
    }),
    width: 250,
    disabled: false,
    widgetMgr: new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    }),
    // @ts-expect-error - upload client fixture does not implement FileUploadClient
    uploadClient: {
      uploadFile: vi.fn().mockImplementation(() => {
        return Promise.resolve()
      }),
      fetchFileURLs: vi.fn().mockImplementation((acceptedFiles: File[]) => {
        return Promise.resolve(
          acceptedFiles.map(file => {
            return new FileURLsProto({
              fileId: file.name,
              uploadUrl: file.name,
              deleteUrl: file.name,
            })
          })
        )
      }),
      deleteFile: vi.fn(),
    },
    ...widgetProps,
  }
}

describe("FileUploader widget tests", () => {
  beforeEach(() => {
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [250],
    })
  })

  it("renders without crashing", () => {
    const props = getProps()
    render(<FileUploader {...props} />)
    const fileUploaderElement = screen.getByTestId("stFileUploader")
    expect(fileUploaderElement).toBeInTheDocument()
  })

  it("sets initial value properly non-empty", () => {
    const props = getProps()
    const { element, widgetMgr } = props

    widgetMgr.setFileUploaderStateValue(
      element.id,
      buildFileUploaderStateProto([
        new FileURLsProto({
          fileId: "filename.txt",
          uploadUrl: "filename.txt",
          deleteUrl: "filename.txt",
        }),
      ]),
      { formId: element.formId, fragmentId: undefined, fromUser: false }
    )

    render(<FileUploader {...props} />)
    const fileNameNode = screen.getByText("filename.txt")
    expect(fileNameNode).toBeInTheDocument()
  })

  it("renders the empty dropzone when widget state has no uploaded files", () => {
    const props = getProps()
    const { element, widgetMgr } = props

    widgetMgr.setFileUploaderStateValue(
      element.id,
      buildFileUploaderStateProto([]),
      { formId: element.formId, fragmentId: undefined, fromUser: false }
    )

    render(<FileUploader {...props} />)

    expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()
    expect(screen.getByText("Upload")).toBeVisible()
  })

  it("shows a label", () => {
    const props = getProps({ label: "Test label" })
    render(<FileUploader {...props} />)

    const labelNode = screen.getByText("Test label")
    expect(labelNode).toBeInTheDocument()
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when hidden", () => {
    const props = getProps({
      label: "Test label",
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.HIDDEN,
      },
    })
    render(<FileUploader {...props} />)

    const labelNode = screen.getByText("Test label")
    expect(labelNode).toBeInTheDocument()
    expect(labelNode).not.toBeVisible()
  })

  it("pass labelVisibility prop to StyledWidgetLabel correctly when collapsed", () => {
    const props = getProps({
      label: "Test label",
      labelVisibility: {
        value: LabelVisibilityProto.LabelVisibilityOptions.COLLAPSED,
      },
    })
    render(<FileUploader {...props} />)

    const labelNode = screen.getByText("Test label")
    expect(labelNode).toBeInTheDocument()
    expect(labelNode).not.toBeVisible()
  })

  it("uploads a single file upload", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZoneInput: HTMLInputElement = screen.getByTestId(
      "stFileUploaderDropzoneInput"
    )

    const fileToUpload = createFile()

    await user.upload(fileDropZoneInput, fileToUpload)

    const fileName = screen.getByTestId("stFileChip")
    expect(fileName.textContent).toContain("filename.txt")
    expect(fileDropZoneInput.files?.[0]).toEqual(fileToUpload)

    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "filename.txt",
          uploadUrl: "filename.txt",
          deleteUrl: "filename.txt",
        },
      ]),
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("can pass fragmentId to setFileUploaderStateValue", async () => {
    const user = userEvent.setup()
    const props = getProps(undefined, { fragmentId: "myFragmentId" })
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZoneInput: HTMLInputElement = screen.getByTestId(
      "stFileUploaderDropzoneInput"
    )

    const fileToUpload = createFile()
    await user.upload(fileDropZoneInput, fileToUpload)

    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "filename.txt",
          uploadUrl: "filename.txt",
          deleteUrl: "filename.txt",
        },
      ]),
      {
        formId: props.element.formId,
        fragmentId: "myFragmentId",
        fromUser: true,
      }
    )
  })

  it("uploads a single file even if too many files are selected", async () => {
    const props = getProps({ multipleFiles: false })
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZone = screen.getByTestId("stFileUploaderDropzone")

    const filesToUpload = [
      new File(["Text in a file!"], "filename1.txt", {
        type: "text/plain",
        lastModified: 0,
      }),
      new File(["Text in an another file!"], "filename2.txt", {
        type: "text/plain",
        lastModified: 0,
      }),
      new File(["Another text in an another file!"], "filename3.txt", {
        type: "text/plain",
        lastModified: 0,
      }),
    ]

    // Drop multiple files onto a single-file dropzone; user.upload on a
    // non-multiple input cannot exercise this rejection path.
    dropFiles(fileDropZone, filesToUpload)

    await waitFor(() =>
      expect(props.uploadClient.uploadFile).toHaveBeenCalledTimes(1)
    )

    const fileElements = screen.getAllByTestId("stFileChip")
    // We should have 3 files. One will be uploading, the other two will
    // be in the error state. Rejected files appear first (added synchronously),
    // accepted files appear last (added after async URL fetch).
    expect(fileElements.length).toBe(3)

    const errors = screen.getAllByRole("alert")

    expect(errors.length).toBe(2)
    expect(errors[0].textContent).toContain("Only one file is allowed.")
    expect(errors[1].textContent).toContain("Only one file is allowed.")

    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "filename1.txt",
          uploadUrl: "filename1.txt",
          deleteUrl: "filename1.txt",
        },
      ]),
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("uploads nothing when every file dropped on a single file uploader has a disallowed type", async () => {
    const props = getProps({ multipleFiles: false, type: [".txt"] })
    render(<FileUploader {...props} />)

    dropFiles(screen.getByTestId("stFileUploaderDropzone"), [
      createFile("first.png", undefined, "image/png"),
      createFile("second.png", undefined, "image/png"),
    ])

    const errors = await screen.findAllByRole("alert")
    expect(errors).toHaveLength(2)
    for (const error of errors) {
      expect(error).toHaveTextContent("image/png files are not allowed.")
      expect(error).not.toHaveTextContent("Only one file is allowed.")
    }
    expect(props.uploadClient.uploadFile).not.toHaveBeenCalled()
  })

  it("replaces file on single file uploader", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZoneInput: HTMLInputElement = screen.getByTestId(
      "stFileUploaderDropzoneInput"
    )

    const firstFile = createFile()

    await user.upload(fileDropZoneInput, firstFile)

    const fileName = screen.getByTestId("stFileChip")
    expect(fileName.textContent).toContain("filename.txt")
    expect(fileDropZoneInput.files?.[0]).toEqual(firstFile)

    expect(props.uploadClient.uploadFile).toHaveBeenCalledTimes(1)
    // setFileUploaderStateValue should have been called once on init and once
    // when the file was uploaded.
    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledTimes(2)

    const secondFile = new File(["Another text in a file"], "filename2.txt", {
      type: "text/plain",
      lastModified: 0,
    })

    // Upload a replacement file
    await user.upload(fileDropZoneInput, secondFile)

    const currentFiles = screen.getAllByTestId("stFileChip")
    expect(currentFiles.length).toBe(1)
    expect(currentFiles[0].textContent).toContain("filename2.txt")
    expect(fileDropZoneInput.files?.[0]).toEqual(secondFile)
    expect(props.uploadClient.uploadFile).toHaveBeenCalledTimes(2)
    // setFileUploaderStateValue should have been called once on init (fromUser false),
    // once when the first file finished uploading, once when the existing file was
    // cleared before the replacement, and once for the replacement upload.
    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledTimes(4)
  })

  it("uploads multiple files, even if some have errors", async () => {
    const user = userEvent.setup({ applyAccept: false })
    const props = getProps({ multipleFiles: true, type: [".txt"] })
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")

    const filesToUpload = [
      new File(["Text in a file!"], "filename1.txt", {
        type: "text/plain",
        lastModified: 0,
      }),
      new File(["Text in a file?"], "filename2.txt", {
        type: "text/plain",
        lastModified: 0,
      }),
      new File(["Another PDF file"], "anotherpdffile.pdf", {
        type: "application/pdf",
        lastModified: 0,
      }),
    ]

    await user.upload(fileDropZoneInput, filesToUpload)

    await waitFor(() =>
      expect(props.uploadClient.uploadFile).toHaveBeenCalledTimes(2)
    )

    const fileNames = screen.getAllByTestId("stFileChip")
    expect(fileNames.length).toBe(3)

    const errorFileNames = screen.getAllByRole("alert")
    expect(errorFileNames.length).toBe(1)

    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "filename1.txt",
          uploadUrl: "filename1.txt",
          deleteUrl: "filename1.txt",
        },
        {
          fileId: "filename2.txt",
          uploadUrl: "filename2.txt",
          deleteUrl: "filename2.txt",
        },
      ]),
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("uploads directory with multiple files successfully", async () => {
    const user = userEvent.setup()
    const props = getProps({
      multipleFiles: true,
      acceptDirectory: true,
      type: [".txt", ".py", ".md"],
    })
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")

    // Simulate directory upload with files in different folders
    const directoryFiles = [
      createFile("project/main.py", "project/main.py"),
      createFile("project/tests/test_main.py", "project/tests/test_main.py"),
      createFile("project/README.md", "project/README.md"),
      createFile("project/config.txt", "project/config.txt"),
    ]

    await user.upload(fileDropZoneInput, directoryFiles)

    await waitFor(() =>
      expect(props.uploadClient.uploadFile).toHaveBeenCalledTimes(4)
    )

    const fileElements = screen.getAllByTestId("stFileChip")
    expect(fileElements.length).toBe(4)

    // Verify all files are accepted since they match the allowed types
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()

    // Verify that setFileUploaderStateValue was called (internal structure may vary)
    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalled()
  })

  it("filters directory upload files by type restrictions", async () => {
    const user = userEvent.setup({ applyAccept: false })
    const props = getProps({
      multipleFiles: true,
      acceptDirectory: true,
      type: [".txt"], // Only allow .txt files
    })
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")

    // Mix of valid and invalid files for directory upload
    const mixedFiles = [
      createFile("docs/valid.txt", "docs/valid.txt"),
      createFile("docs/subfolder/another.txt", "docs/subfolder/another.txt"),
      createFile("docs/image.jpg", "docs/image.jpg", "image/jpeg"),
      createFile("docs/document.pdf", "docs/document.pdf", "application/pdf"),
    ]

    await user.upload(fileDropZoneInput, mixedFiles)

    await waitFor(() =>
      expect(props.uploadClient.uploadFile).toHaveBeenCalledTimes(2)
    )

    const fileElements = screen.getAllByTestId("stFileChip")
    expect(fileElements.length).toBe(4)

    // Should have 2 error messages for the rejected files that don't match file type
    const errorElements = screen.queryAllByRole("alert")
    expect(errorElements.length).toBe(2)

    // Only valid .txt files should be uploaded - verify widget state was updated
    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalled()
  })

  it("rejects directory files that the dropzone accepted but have a disallowed type", async () => {
    const props = getProps({
      multipleFiles: true,
      acceptDirectory: true,
      type: [".txt"],
    })
    render(<FileUploader {...props} />)

    dropFiles(screen.getByTestId("stFileUploaderDropzone"), [
      createMozFile("docs/valid.txt"),
      createMozFile("docs/image.jpg"),
    ])

    await waitFor(() =>
      expect(props.uploadClient.uploadFile).toHaveBeenCalledTimes(1)
    )
    expect(props.uploadClient.fetchFileURLs).toHaveBeenCalledWith([
      expect.objectContaining({ name: "docs/valid.txt" }),
    ])
    expect(screen.getAllByTestId("stFileChip")).toHaveLength(2)
    expect(screen.getByRole("alert")).toHaveTextContent(
      "application/x-moz-file files are not allowed."
    )
  })

  it("renders directory upload button text correctly", () => {
    const props = getProps({
      multipleFiles: true,
      acceptDirectory: true,
    })
    render(<FileUploader {...props} />)

    expect(screen.getByText("Upload directories")).toBeVisible()
  })

  it("sets webkitdirectory attribute for directory uploads", () => {
    const props = getProps({
      multipleFiles: true,
      acceptDirectory: true,
    })
    render(<FileUploader {...props} />)

    const fileDropZoneInput: HTMLInputElement = screen.getByTestId(
      "stFileUploaderDropzoneInput"
    )
    expect(fileDropZoneInput).toHaveAttribute("webkitdirectory", "")
  })

  it("preserves directory structure in file names", async () => {
    const user = userEvent.setup()
    const props = getProps({
      multipleFiles: true,
      acceptDirectory: true,
    })
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZoneInput: HTMLInputElement = screen.getByTestId(
      "stFileUploaderDropzoneInput"
    )

    // Create files with webkitRelativePath to simulate directory structure
    const directoryFiles = [
      createFile("project/src/main.py", "project/src/main.py"),
      createFile("project/tests/test_main.py", "project/tests/test_main.py"),
    ]

    await user.upload(fileDropZoneInput, directoryFiles)

    // Files should show with their relative paths
    const fileElements = screen.getAllByTestId("stFileChip")
    expect(fileElements).toHaveLength(2)

    // Check that both files are present via their title attributes
    // (chip text may be truncated by truncateFilename)
    const fileNameElements = screen.getAllByTestId("stFileChipName")
    const fileTitles = fileNameElements.map(el => el.getAttribute("title"))
    expect(fileTitles).toEqual(
      expect.arrayContaining([
        "project/src/main.py",
        "project/tests/test_main.py",
      ])
    )
  })

  it("handles empty directory upload gracefully", async () => {
    const props = getProps({
      multipleFiles: true,
      acceptDirectory: true,
    })
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZone = screen.getByTestId("stFileUploaderDropzone")

    // Simulate empty directory. userEvent.upload no-ops on an empty selection,
    // so dispatch the drop directly to actually exercise the empty-drop path.
    dropFiles(fileDropZone, [])

    await waitFor(() => {
      // No upload calls should be made
      expect(props.uploadClient.uploadFile).not.toHaveBeenCalled()
    })

    // No file elements should be created
    expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()

    // Widget state should be initialized but not updated with files for empty directory
    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledTimes(1)
  })

  it("displays correct instructions for directory upload", () => {
    const props = getProps({
      multipleFiles: true,
      acceptDirectory: true,
    })
    render(<FileUploader {...props} />)

    // Check that browse button shows directory text
    const browseButton = screen.getByText("Upload directories")
    expect(browseButton).toBeVisible()

    // Verify dropzone has webkitdirectory attribute
    const input = screen.getByTestId("stFileUploaderDropzoneInput")
    expect(input).toHaveAttribute("webkitdirectory", "")
  })

  it("can delete completed upload", async () => {
    const user = userEvent.setup()
    const props = getProps({ multipleFiles: true })
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")

    // Upload two files
    await user.upload(fileDropZoneInput, createFile("filename1.txt"))
    await user.upload(fileDropZoneInput, createFile("filename2.txt"))

    const fileNames = screen.getAllByTestId("stFileChip")
    expect(fileNames.length).toBe(2)
    expect(fileNames[0].textContent).toContain("filename1.txt")
    expect(fileNames[1].textContent).toContain("filename2.txt")

    // WidgetStateManager should have been called with our two file IDs and first time with empty state
    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledTimes(3)

    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenLastCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "filename1.txt",
          uploadUrl: "filename1.txt",
          deleteUrl: "filename1.txt",
        },
        {
          fileId: "filename2.txt",
          uploadUrl: "filename2.txt",
          deleteUrl: "filename2.txt",
        },
      ]),
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )

    const firstDeleteBtn = screen.getAllByTestId("stFileChipDeleteBtn")[0]

    await user.click(within(firstDeleteBtn).getByRole("button"))

    // We should only have a single file - the second file from the original upload list (filename2.txt).
    const fileNamesAfterDelete = screen.getAllByTestId("stFileChip")
    expect(fileNamesAfterDelete.length).toBe(1)
    expect(fileNamesAfterDelete[0].textContent).toContain("filename2.txt")

    // WidgetStateManager should have been called with the file ID
    // of the remaining file. This should be the fourth time WidgetStateManager
    // has been updated.
    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledTimes(4)
    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenLastCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "filename2.txt",
          uploadUrl: "filename2.txt",
          deleteUrl: "filename2.txt",
        },
      ]),
      { formId: props.element.formId, fragmentId: undefined, fromUser: true }
    )
  })

  it("does not allow deleting files when disabled", async () => {
    const user = userEvent.setup()
    const props = getProps({ multipleFiles: true }, { disabled: true })
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")

    // Seed an existing uploaded file before rendering (simulates server state)
    props.widgetMgr.setFileUploaderStateValue(
      props.element.id,
      buildFileUploaderStateProto([
        new FileURLsProto({
          fileId: "file1.txt",
          uploadUrl: "file1.txt",
          deleteUrl: "file1.txt",
        }),
      ]),
      { formId: props.element.formId, fragmentId: undefined, fromUser: false }
    )

    render(<FileUploader {...props} />)

    // There should be one file displayed and a delete button present but disabled
    const deleteBtns = screen.getAllByTestId("stFileChipDeleteBtn")
    expect(deleteBtns.length).toBe(1)
    const buttonEl = within(deleteBtns[0]).getByRole("button")
    expect(buttonEl).toBeDisabled()

    // Clicking should not change files nor trigger state update
    await user.click(buttonEl)
    expect(screen.getAllByTestId("stFileChip").length).toBe(1)
  })

  it("allows deleting files when enabled", async () => {
    const user = userEvent.setup()
    const props = getProps({ multipleFiles: true })
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")
    await user.upload(
      fileDropZoneInput,
      new File(["a"], "file1.txt", { type: "text/plain" })
    )
    const deleteBtn = screen.getByTestId("stFileChipDeleteBtn")
    const buttonEl = within(deleteBtn).getByRole("button")
    expect(buttonEl).not.toBeDisabled()
    await user.click(buttonEl)
    expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()
  })

  it("can delete in-progress upload", async () => {
    const user = userEvent.setup()
    const props = getProps()

    // Mock the uploadFile method to return a promise that never resolves to test updating state
    props.uploadClient.uploadFile = vi.fn().mockImplementation(() => {
      return new Promise(() => {})
    })

    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")

    await user.upload(fileDropZoneInput, createFile())

    const spinner = screen.getByTestId("stFileChipIconSpinner")
    expect(spinner).toBeInTheDocument()

    // and then immediately delete it before upload "completes"
    const deleteBtn = screen.getByTestId("stFileChipDeleteBtn")

    await user.click(within(deleteBtn).getByRole("button"))

    expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()

    // WidgetStateManager will still have been called once, during component mounting
    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledTimes(1)
    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledWith(
      props.element.id,
      buildFileUploaderStateProto([]),
      { formId: props.element.formId, fragmentId: undefined, fromUser: false }
    )
  })

  it("does not restore a deleted file when its upload resolves afterwards", async () => {
    const user = userEvent.setup()
    const props = getProps()
    let resolveUpload: () => void = () => {}
    props.uploadClient.uploadFile = vi.fn(
      () =>
        new Promise<void>(resolve => {
          resolveUpload = resolve
        })
    )
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    await user.upload(
      screen.getByTestId("stFileUploaderDropzoneInput"),
      createFile()
    )
    expect(screen.getByTestId("stFileChipIconSpinner")).toBeVisible()

    await user.click(
      within(screen.getByTestId("stFileChipDeleteBtn")).getByRole("button")
    )
    expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()

    await act(async () => {
      resolveUpload()
      await Promise.resolve()
    })

    expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()
    // Mounting commits the empty value; deleting the in-flight file does not
    // commit again.
    expect(props.widgetMgr.setFileUploaderStateValue).toHaveBeenCalledTimes(1)
  })

  it("can delete file with ErrorStatus", async () => {
    const user = userEvent.setup({ applyAccept: false })
    const props = getProps({ multipleFiles: false, type: [".txt"] })
    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")

    const filesToUpload = [
      new File(["Another PDF file"], "anotherpdffile.pdf", {
        type: "application/pdf",
        lastModified: 0,
      }),
    ]

    // Drop a file with an error (wrong extension)
    await user.upload(fileDropZoneInput, filesToUpload)

    await waitFor(() =>
      expect(screen.getAllByTestId("stFileChip").length).toBe(1)
    )

    const errorFileNames = screen.getAllByRole("alert")
    expect(errorFileNames.length).toBe(1)

    // Delete the file
    const firstDeleteBtn = screen.getAllByTestId("stFileChipDeleteBtn")[0]

    await user.click(within(firstDeleteBtn).getByRole("button"))

    // File should be gone
    expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()
  })

  it("handles upload error", async () => {
    const user = userEvent.setup()
    const props = getProps()
    vi.spyOn(props.widgetMgr, "setFileUploaderStateValue")
    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")

    // Upload a file that will be rejected by the server
    props.uploadClient.uploadFile = vi
      .fn()
      .mockRejectedValue(new Error("random upload error!"))

    await user.upload(fileDropZoneInput, createFile())

    // Our file should have an error status
    const errorAlert = screen.getByRole("alert")
    expect(errorAlert.textContent).toContain("random upload error!")
  })

  it("shows an ErrorStatus when File extension is not allowed", async () => {
    const user = userEvent.setup({ applyAccept: false })
    const props = getProps({ multipleFiles: false, type: [".png"] })
    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")

    const filesToUpload = [
      new File(["TXT file"], "txtfile.txt", {
        type: "text/plain",
        lastModified: 0,
      }),
    ]

    // Drop a file with an error (wrong extension)
    await user.upload(fileDropZoneInput, filesToUpload)

    await waitFor(() =>
      expect(screen.getAllByTestId("stFileChip").length).toBe(1)
    )

    const errorAlert = screen.getByRole("alert")
    expect(errorAlert.textContent).toContain(
      "text/plain files are not allowed."
    )
  })

  it("shows an ErrorStatus when maxUploadSizeMb = 0", async () => {
    const user = userEvent.setup()
    const props = getProps({ maxUploadSizeMb: 0 })
    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")

    await user.upload(fileDropZoneInput, createFile())

    const errorAlert = screen.getByRole("alert")
    expect(errorAlert.textContent).toContain("File must be 0.0B or smaller.")
  })

  it("marks files as error when fetching upload URLs fails", async () => {
    const user = userEvent.setup()
    const props = getProps()
    props.uploadClient.fetchFileURLs = vi
      .fn()
      .mockRejectedValue("fetch URLs failed")

    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")
    await user.upload(fileDropZoneInput, createFile("failing.txt"))

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("fetch URLs failed")
    )

    expect(props.uploadClient.uploadFile).not.toHaveBeenCalled()
  })

  it("shows uploading spinner while file is in-flight", async () => {
    const user = userEvent.setup()
    const props = getProps()
    props.uploadClient.uploadFile = vi
      .fn()
      .mockImplementation(() => new Promise(() => {}))

    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")
    await user.upload(fileDropZoneInput, createFile("inflight.txt"))

    await waitFor(() => {
      expect(screen.getByTestId("stFileChipIconSpinner")).toBeInTheDocument()
    })
  })

  it("shows add files button after uploading a file", async () => {
    const user = userEvent.setup()
    const props = getProps({ multipleFiles: true })

    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")
    await user.upload(fileDropZoneInput, createFile("file1.txt"))

    await waitFor(() => {
      expect(screen.getByTestId("stFileChip")).toBeInTheDocument()
    })

    const addButton = screen.getByLabelText("Add files")
    expect(addButton).toBeInTheDocument()
  })

  it("does not show add files button when no files are uploaded", () => {
    const props = getProps()
    render(<FileUploader {...props} />)

    expect(screen.queryByLabelText("Add files")).not.toBeInTheDocument()
    expect(
      screen.getByTestId("stFileUploaderDropzoneInstructions")
    ).toBeInTheDocument()
  })

  it("resets its value when form is cleared", async () => {
    const user = userEvent.setup()
    const props = getProps({ multipleFiles: true, formId: "form-id" })

    props.widgetMgr.setFormSubmitBehaviors("form-id", true)

    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")

    await user.upload(fileDropZoneInput, createFile("filename1.txt"))
    await user.upload(fileDropZoneInput, createFile("filename2.txt"))

    expect(screen.getAllByTestId("stFileChip").length).toBe(2)

    act(() => {
      props.widgetMgr.submitForm("form-id", undefined)
    })

    await waitFor(() => {
      expect(screen.queryAllByTestId("stFileChip")).toHaveLength(0)
    })
  })
})

describe("on_change='ignore' mode", () => {
  beforeEach(() => {
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [250],
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  // Let a scheduled rerun flush before asserting whether one was sent.
  async function flushScheduledRerun(): Promise<void> {
    await act(async () => {
      await new Promise(resolve => {
        setTimeout(resolve, 0)
      })
    })
  }

  function createWidgetMgrWithRerunSpy(): {
    widgetMgr: WidgetStateManager
    sendRerunBackMsg: ReturnType<typeof vi.fn>
  } {
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    return { widgetMgr, sendRerunBackMsg }
  }

  it("passes triggerRerun: false when ignoreRerun is true", async () => {
    const user = userEvent.setup()
    const { widgetMgr, sendRerunBackMsg } = createWidgetMgrWithRerunSpy()
    const props = getProps({ ignoreRerun: true }, { widgetMgr })
    const setFileUploaderStateValueSpy = vi.spyOn(
      props.widgetMgr,
      "setFileUploaderStateValue"
    )

    render(<FileUploader {...props} />)
    setFileUploaderStateValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")
    await user.upload(fileDropZoneInput, createFile())

    await waitFor(() => {
      expect(setFileUploaderStateValueSpy).toHaveBeenCalled()
    })
    expect(setFileUploaderStateValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "filename.txt",
          uploadUrl: "filename.txt",
          deleteUrl: "filename.txt",
        },
      ]),
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(screen.getByTestId("stFileChip").textContent).toContain(
      "filename.txt"
    )
  })

  it("does not pass triggerRerun when ignoreRerun is false", async () => {
    const user = userEvent.setup()
    const { widgetMgr, sendRerunBackMsg } = createWidgetMgrWithRerunSpy()
    const props = getProps({ ignoreRerun: false }, { widgetMgr })
    const setFileUploaderStateValueSpy = vi.spyOn(
      props.widgetMgr,
      "setFileUploaderStateValue"
    )

    render(<FileUploader {...props} />)
    setFileUploaderStateValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")
    await user.upload(fileDropZoneInput, createFile())

    await waitFor(() => {
      expect(setFileUploaderStateValueSpy).toHaveBeenCalled()
    })
    expect(setFileUploaderStateValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "filename.txt",
          uploadUrl: "filename.txt",
          deleteUrl: "filename.txt",
        },
      ]),
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
      }
    )
    await flushScheduledRerun()
    expect(sendRerunBackMsg).toHaveBeenCalled()
  })

  it("passes triggerRerun: false when an uploaded file is deleted", async () => {
    const user = userEvent.setup()
    const { widgetMgr, sendRerunBackMsg } = createWidgetMgrWithRerunSpy()
    const props = getProps(
      { ignoreRerun: true, multipleFiles: true },
      { widgetMgr }
    )
    const setFileUploaderStateValueSpy = vi.spyOn(
      props.widgetMgr,
      "setFileUploaderStateValue"
    )

    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")
    await user.upload(fileDropZoneInput, createFile("filename1.txt"))
    await user.upload(fileDropZoneInput, createFile("filename2.txt"))
    await waitFor(() => {
      expect(screen.getAllByTestId("stFileChip")).toHaveLength(2)
    })

    setFileUploaderStateValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const firstDeleteBtn = screen.getAllByTestId("stFileChipDeleteBtn")[0]
    await user.click(within(firstDeleteBtn).getByRole("button"))

    await waitFor(() => {
      expect(setFileUploaderStateValueSpy).toHaveBeenCalled()
    })
    expect(setFileUploaderStateValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "filename2.txt",
          uploadUrl: "filename2.txt",
          deleteUrl: "filename2.txt",
        },
      ]),
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false when a single file is replaced", async () => {
    const user = userEvent.setup()
    const { widgetMgr, sendRerunBackMsg } = createWidgetMgrWithRerunSpy()
    const props = getProps({ ignoreRerun: true }, { widgetMgr })
    const setFileUploaderStateValueSpy = vi.spyOn(
      props.widgetMgr,
      "setFileUploaderStateValue"
    )

    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")
    await user.upload(fileDropZoneInput, createFile("file1.txt"))
    await waitFor(() => {
      expect(screen.getByTestId("stFileChip").textContent).toContain(
        "file1.txt"
      )
    })

    setFileUploaderStateValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await user.upload(fileDropZoneInput, createFile("file2.txt"))
    await waitFor(() => {
      expect(screen.getByTestId("stFileChip").textContent).toContain(
        "file2.txt"
      )
    })

    expect(setFileUploaderStateValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "file2.txt",
          uploadUrl: "file2.txt",
          deleteUrl: "file2.txt",
        },
      ]),
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
    expect(screen.getAllByTestId("stFileChip")).toHaveLength(1)
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("passes triggerRerun: false when another file is added", async () => {
    const user = userEvent.setup()
    const { widgetMgr, sendRerunBackMsg } = createWidgetMgrWithRerunSpy()
    const props = getProps(
      { ignoreRerun: true, multipleFiles: true },
      { widgetMgr }
    )
    const setFileUploaderStateValueSpy = vi.spyOn(
      props.widgetMgr,
      "setFileUploaderStateValue"
    )

    render(<FileUploader {...props} />)

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")
    await user.upload(fileDropZoneInput, createFile("file1.txt"))
    await waitFor(() => {
      expect(screen.getByTestId("stFileChip").textContent).toContain(
        "file1.txt"
      )
    })

    setFileUploaderStateValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    await user.upload(fileDropZoneInput, createFile("file2.txt"))
    await waitFor(() => {
      expect(screen.getAllByTestId("stFileChip")).toHaveLength(2)
    })

    expect(setFileUploaderStateValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "file1.txt",
          uploadUrl: "file1.txt",
          deleteUrl: "file1.txt",
        },
        {
          fileId: "file2.txt",
          uploadUrl: "file2.txt",
          deleteUrl: "file2.txt",
        },
      ]),
      {
        formId: props.element.formId,
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
  })

  it("does not change form batching when ignoreRerun is true", async () => {
    const user = userEvent.setup()
    const sendRerunBackMsg = vi.fn()
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg,
      formsDataChanged: vi.fn(),
    })
    const props = getProps(
      {
        ignoreRerun: true,
        formId: "testForm",
      },
      { widgetMgr }
    )
    const setFileUploaderStateValueSpy = vi.spyOn(
      props.widgetMgr,
      "setFileUploaderStateValue"
    )

    render(<FileUploader {...props} />)
    setFileUploaderStateValueSpy.mockClear()
    sendRerunBackMsg.mockClear()

    const fileDropZoneInput = screen.getByTestId("stFileUploaderDropzoneInput")
    await user.upload(fileDropZoneInput, createFile())

    await waitFor(() => {
      expect(setFileUploaderStateValueSpy).toHaveBeenCalled()
    })
    expect(setFileUploaderStateValueSpy).toHaveBeenLastCalledWith(
      props.element.id,
      buildFileUploaderStateProto([
        {
          fileId: "filename.txt",
          uploadUrl: "filename.txt",
          deleteUrl: "filename.txt",
        },
      ]),
      {
        formId: "testForm",
        fragmentId: undefined,
        fromUser: true,
        triggerRerun: false,
      }
    )
    await flushScheduledRerun()
    expect(sendRerunBackMsg).not.toHaveBeenCalled()
    expect(
      widgetMgr.getFileUploaderStateValue(props.element)?.uploadedFileInfo
    ).toMatchObject([{ fileId: "filename.txt" }])
  })
})
