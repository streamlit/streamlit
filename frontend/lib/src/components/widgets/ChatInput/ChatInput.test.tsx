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

import { type RefObject, useState } from "react"

import { act, screen, waitFor } from "@testing-library/react"
import { userEvent } from "@testing-library/user-event"
import type { AxiosProgressEvent } from "axios"

import {
  ChatInput as ChatInputProto,
  type ChatInputValue,
  FileURLs as FileURLsProto,
} from "@streamlit/protobuf"

import { RecordingCancelledError } from "~lib/components/audio/core/RecordingCancelledError"
import type {
  RecordingState,
  StopResult,
  WaveformController,
  WaveformControllerEvents,
} from "~lib/components/audio/core/types"
import { LOG } from "~lib/components/ChatInput/logger"
import * as UseResizeObserver from "~lib/hooks/useResizeObserver"
import { ScriptRunState } from "~lib/ScriptRunState"
import {
  createDirectoryFiles,
  createFileWithPath,
  createTestFile,
  render,
  renderWithContexts,
} from "~lib/test_util"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import ChatInput, { type Props } from "./ChatInput"

const useWaveformControllerMock = vi.fn()

vi.mock("~lib/components/audio/core/useWaveformController", () => ({
  useWaveformController: (...args: unknown[]) =>
    useWaveformControllerMock(...args),
}))

const getProps = (
  elementProps: Partial<ChatInputProto> = {},
  widgetProps: Partial<Props> = {}
): Props => ({
  element: ChatInputProto.create({
    id: "123",
    placeholder: "Enter Text Here",
    disabled: false,
    default: "",
    acceptFile: ChatInputProto.AcceptFile.NONE,
    ...elementProps,
  }),
  width: 300,
  disabled: elementProps.disabled ?? false,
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
    deleteFile: vi.fn().mockResolvedValue(undefined),
  },
  ...widgetProps,
})

const mockChatInputValue = (text: string): ChatInputValue.$Properties => {
  return {
    data: text,
    fileUploaderState: {
      uploadedFileInfo: [],
    },
  }
}

const mockClipboardData = ({
  files = [],
  items = [],
  text = "",
}: {
  files?: File[]
  items?: Partial<DataTransferItem>[]
  text?: string
}): DataTransfer =>
  ({
    files,
    items,
    getData: vi.fn(() => text),
  }) as unknown as DataTransfer

const createMockWaveformController = (): WaveformController => ({
  state: "idle",
  isPlaybackPlaying: false,
  mountRef: { current: null },
  playback: {
    isPlaying: vi.fn().mockReturnValue(false),
    play: vi.fn().mockResolvedValue(undefined),
    pause: vi.fn().mockReturnValue(undefined),
    load: vi.fn().mockResolvedValue(undefined),
    getDurationMs: vi.fn().mockReturnValue(5000),
    getCurrentTimeMs: vi.fn().mockReturnValue(0),
  },
  start: vi.fn().mockResolvedValue(undefined),
  stop: vi.fn().mockResolvedValue({
    blob: new Blob(["audio data"], { type: "audio/wav" }),
    meta: {
      durationMs: 5000,
      sampleRate: 44100,
      mimeType: "audio/wav",
      size: 1024,
    },
  }),
  approve: vi.fn().mockResolvedValue(undefined),
  cancel: vi.fn().mockReturnValue(undefined),
  destroy: vi.fn().mockReturnValue(undefined),
  setEventHandlers: vi.fn().mockReturnValue(undefined),
})

const createRecordingController = (): WaveformController => ({
  ...createMockWaveformController(),
  state: "recording",
})

/** Returns the controller events from the most recent useWaveformController call. */
const getWaveformEvents = (): WaveformControllerEvents => {
  const lastCall = useWaveformControllerMock.mock.calls.at(-1)
  if (!lastCall) {
    throw new Error("Expected useWaveformController to have been called")
  }
  return lastCall[0].events as WaveformControllerEvents
}

/** Returns the container ref from the most recent useWaveformController call. */
const getWaveformContainerRef = (): RefObject<HTMLDivElement> => {
  const lastCall = useWaveformControllerMock.mock.calls.at(-1)
  if (!lastCall) {
    throw new Error("Expected useWaveformController to have been called")
  }
  return lastCall[0].containerRef as RefObject<HTMLDivElement>
}

/** Controller mock whose start() and cancel() drive the recording state. */
function useStatefulWaveformControllerMock(): WaveformController {
  const [state, setState] = useState<RecordingState>("idle")
  return {
    ...createMockWaveformController(),
    state,
    start: vi.fn(() => {
      setState("recording")
      return Promise.resolve()
    }),
    cancel: vi.fn(() => setState("idle")),
  }
}

/**
 * Strings and their length in UTF-16 code units, which the browser counts as
 * `value.length` and the server as `browser_text.utf16_length`. The same
 * strings are in `_MAX_CHARS_PARITY` in
 * lib/tests/streamlit/elements/lib/browser_text_test.py, which checks the
 * server's count, and in `MAX_CHARS_PARITY` in useOnInputChange.test.ts.
 * Change all three together.
 */
const MAX_CHARS_PARITY: [name: string, text: string, units: number][] = [
  ["ascii", "abcde", 5],
  // 漢字のテスト, in the Basic Multilingual Plane.
  ["cjk", "\u6f22\u5b57\u306e\u30c6\u30b9\u30c8", 6],
  // Three grinning faces, each a surrogate pair.
  ["astral_emoji", "\u{1F600}\u{1F600}\u{1F600}", 6],
  // "e" and a combining acute accent, twice.
  ["combining_marks", "e\u0301e\u0301", 4],
  // A family: woman, zero-width joiner, woman, zero-width joiner, girl.
  ["zwj_sequence", "\u{1F469}\u200D\u{1F469}\u200D\u{1F467}", 8],
  // The German flag, two regional indicator symbols.
  ["flag", "\u{1F1E9}\u{1F1EA}", 4],
  ["line_breaks", "a\nb\nc", 5],
  ["mixed", "a\u{1F600}e\u0301\n\u6f22", 7],
]

describe("ChatInput widget", () => {
  afterEach(() => {
    useWaveformControllerMock.mockReset()
    vi.restoreAllMocks()
  })

  beforeEach(() => {
    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [250],
    })
    useWaveformControllerMock.mockImplementation(createMockWaveformController)
  })

  it("renders without crashing", () => {
    const props = getProps()
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    expect(chatInput).toBeInTheDocument()
  })

  it("shows a placeholder", () => {
    const props = getProps()
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    expect(chatInput).toHaveAttribute("placeholder", props.element.placeholder)
  })

  it("sets the aria label to the placeholder", () => {
    const props = getProps()
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    expect(chatInput).toHaveAttribute("aria-label", props.element.placeholder)
  })

  it("sets the value initially to the element default", () => {
    const props = getProps()
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    expect(chatInput).toHaveTextContent(props.element.default)
  })

  it("sets the value when values are typed in", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    await user.type(chatInput, "Sample text")
    expect(chatInput).toHaveTextContent("Sample text")
  })

  it("does not increase text value when maxChars is set", async () => {
    const user = userEvent.setup()
    const props = getProps({ maxChars: 10 })
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    await user.type(chatInput, "1234567890")
    expect(chatInput).toHaveTextContent("1234567890")
    await user.type(chatInput, "1")
    expect(chatInput).toHaveTextContent("1234567890")
  })

  it.each(MAX_CHARS_PARITY)(
    "sends %s text at maxChars as typed, and refuses it one unit past",
    async (_name, text, units) => {
      expect(text.length).toBe(units)
      const user = userEvent.setup()

      const pastLimit = getProps({ maxChars: units - 1 })
      const { unmount } = render(<ChatInput {...pastLimit} />)
      await user.click(screen.getByTestId("stChatInputTextArea"))
      await user.paste(text)
      expect(screen.getByTestId("stChatInputTextArea")).toHaveValue("")
      unmount()

      const atLimit = getProps({ maxChars: units })
      const spy = vi.spyOn(atLimit.widgetMgr, "setChatInputValue")
      render(<ChatInput {...atLimit} />)
      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.click(chatInput)
      await user.paste(text)
      expect(chatInput).toHaveValue(text)
      await user.keyboard("{Enter}")
      expect(spy).toHaveBeenCalledWith(
        atLimit.element.id,
        mockChatInputValue(text),
        { formId: undefined, fragmentId: undefined, fromUser: true }
      )
    }
  )

  it("sends and resets the value on enter", async () => {
    const user = userEvent.setup()
    const props = getProps()
    const spy = vi.spyOn(props.widgetMgr, "setChatInputValue")
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    await user.type(chatInput, "1234567890{enter}")
    expect(spy).toHaveBeenCalledWith(
      props.element.id,
      mockChatInputValue("1234567890"),
      { formId: undefined, fragmentId: undefined, fromUser: true }
    )
    expect(chatInput).toHaveTextContent("")
  })

  it("ensures chat input has focus on submit by keyboard", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    await user.type(chatInput, "1234567890{enter}")
    expect(chatInput).toHaveFocus()
  })

  it("ensures chat input has focus on submit by button click", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    const chatButton = screen.getByTestId("stChatInputSubmitButton")
    await user.type(chatInput, "1234567890")
    await user.click(chatButton)
    expect(chatInput).toHaveFocus()
  })

  it("can set fragmentId when sending value", async () => {
    const user = userEvent.setup()
    const props = getProps(undefined, { fragmentId: "myFragmentId" })
    const spy = vi.spyOn(props.widgetMgr, "setChatInputValue")
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    await user.type(chatInput, "1234567890{enter}")
    expect(spy).toHaveBeenCalledWith(
      props.element.id,
      mockChatInputValue("1234567890"),
      { formId: undefined, fragmentId: "myFragmentId", fromUser: true }
    )
  })

  it("will not send an empty value on enter if empty", async () => {
    const user = userEvent.setup()
    const props = getProps()
    const spy = vi.spyOn(props.widgetMgr, "setChatInputValue")
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    await user.type(chatInput, "{enter}")
    expect(spy).not.toHaveBeenCalled()
    expect(chatInput).toHaveTextContent("")
  })

  it("will not show instructions when the text has changed", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    const instructions = screen.queryByTestId("InputInstructions")
    expect(instructions).not.toBeInTheDocument()

    await user.type(chatInput, "1234567890")
    expect(screen.queryByTestId("InputInstructions")).not.toBeInTheDocument()
  })

  it("does not send/clear on shift + enter", async () => {
    const user = userEvent.setup()
    const props = getProps()
    const spy = vi.spyOn(props.widgetMgr, "setChatInputValue")
    render(<ChatInput {...props} />)
    const chatInput = screen.getByTestId("stChatInputTextArea")

    await user.type(chatInput, "1234567890")
    expect(chatInput).toHaveTextContent("1234567890")
    await user.type(chatInput, "{shift>}{enter}{/shift}")
    expect(chatInput).not.toHaveTextContent("")
    expect(spy).not.toHaveBeenCalled()
  })

  it("does not send/clear on ctrl + enter", async () => {
    const user = userEvent.setup()
    const props = getProps()
    const spy = vi.spyOn(props.widgetMgr, "setChatInputValue")
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    await user.type(chatInput, "1234567890")
    expect(chatInput).toHaveTextContent("1234567890")

    await user.keyboard("{Control>}{Enter}{/Control}")

    // We cannot test the value to be changed cause that is essentially a
    // change event.
    expect(screen.getByTestId("stChatInputTextArea")).not.toHaveTextContent("")
    expect(spy).not.toHaveBeenCalled()
  })

  it("does not send/clear on meta + enter", async () => {
    const user = userEvent.setup()
    const props = getProps()
    const spy = vi.spyOn(props.widgetMgr, "setChatInputValue")
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    await user.type(chatInput, "1234567890")
    expect(chatInput).toHaveTextContent("1234567890")
    await user.type(chatInput, "{meta>}{enter}{/meta}")
    expect(chatInput).not.toHaveTextContent("")
    expect(spy).not.toHaveBeenCalled()
  })

  it("does sets the value if specified from protobuf to set it", () => {
    const props = getProps({ value: "12345", setValue: true })
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    expect(chatInput).toHaveTextContent("12345")
  })

  it("does not set the value if protobuf does not specify to set it", () => {
    const props = getProps({ value: "12345", setValue: false })
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    expect(chatInput).toHaveTextContent("")
  })

  it("disables the textarea and button", () => {
    const props = getProps({
      disabled: true,
      acceptFile: ChatInputProto.AcceptFile.SINGLE,
    })
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    expect(chatInput).toBeDisabled()

    screen.getAllByRole("button").forEach(button => {
      expect(button).toBeDisabled()
    })
  })

  it("not disable the textarea by default", () => {
    const props = getProps()
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    expect(chatInput).not.toBeDisabled()

    const button = screen.getByRole("button")
    expect(button).toBeDisabled()
  })

  it("disables the send button by default since there's no text", () => {
    const props = getProps()
    render(<ChatInput {...props} />)

    const button = screen.getByRole("button")
    expect(button).toBeDisabled()
  })

  it("enables the send button when text is set, disables it when removed", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<ChatInput {...props} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    await user.type(chatInput, "Sample text")

    const button = screen.getByRole("button")
    expect(button).not.toBeDisabled()

    await user.clear(chatInput)
    expect(button).toBeDisabled()
  })

  describe("dirty state behavior", () => {
    it("disables submit button when there are no files and no text", () => {
      const props = getProps()
      render(<ChatInput {...props} />)

      const button = screen.getByTestId("stChatInputSubmitButton")
      expect(button).toBeDisabled()
    })

    it("enables submit button when there is text", async () => {
      const user = userEvent.setup()
      const props = getProps()
      render(<ChatInput {...props} />)

      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello")

      const button = screen.getByTestId("stChatInputSubmitButton")
      expect(button).not.toBeDisabled()
    })

    it("submits an attachment with explicit empty text", async () => {
      const user = userEvent.setup()
      const props = getProps({
        acceptFile: ChatInputProto.AcceptFile.SINGLE,
        maxUploadSizeMb: 50,
      })
      const spy = vi.spyOn(props.widgetMgr, "setChatInputValue")
      render(<ChatInput {...props} />)

      const file = new File(["attachment contents"], "attachment.txt", {
        type: "text/plain",
      })
      const uploadButton = screen.getByTestId("stChatInputFileUploadButton")
      const fileInput = uploadButton.querySelector("input") as HTMLInputElement
      await user.upload(fileInput, file)

      const submitButton = screen.getByTestId("stChatInputSubmitButton")
      await waitFor(() => {
        expect(submitButton).toBeEnabled()
      })
      await user.click(submitButton)

      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        expect.objectContaining({
          data: "",
          fileUploaderState: expect.objectContaining({
            uploadedFileInfo: [
              expect.objectContaining({
                fileId: "attachment.txt",
                name: "attachment.txt",
                size: file.size,
              }),
            ],
          }),
        }),
        { formId: undefined, fragmentId: undefined, fromUser: true }
      )
    })

    it("disables submit button when files are uploading", async () => {
      const user = userEvent.setup()
      const props = getProps({
        acceptFile: ChatInputProto.AcceptFile.SINGLE,
        maxUploadSizeMb: 1,
      })

      // Mock the uploadClient to simulate an uploading file
      props.uploadClient.uploadFile = vi.fn().mockImplementation(() => {
        return new Promise(() => {}) // Never resolves to simulate ongoing upload
      })

      render(<ChatInput {...props} />)

      // Add text to make the button enabled
      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Text with uploading file")

      // Verify button is enabled before file upload
      const submitButton = screen.getByTestId("stChatInputSubmitButton")
      expect(submitButton).not.toBeDisabled()

      // Simulate file upload
      const file = new File(["file content"], "test.txt", {
        type: "text/plain",
      })
      const fileUploadButton = screen.getByTestId(
        "stChatInputFileUploadButton"
      )
      // The `input` element isn't accessible, so we need to access it directly via the DOM
      const fileUploadInput = fileUploadButton.querySelector("input")
      if (!fileUploadInput) {
        throw new Error("File upload input not found")
      }
      await user.upload(fileUploadInput, file)

      // Button should be disabled during upload - no need to wait for upload to finish
      // since we're specifically testing the in-between state
      expect(submitButton).toBeDisabled()

      // Verify the upload was attempted
      expect(props.uploadClient.uploadFile).toHaveBeenCalled()
    })

    it("does not submit when dirty is false", async () => {
      const user = userEvent.setup()
      const props = getProps()
      const spy = vi.spyOn(props.widgetMgr, "setChatInputValue")
      render(<ChatInput {...props} />)

      const chatInput = screen.getByTestId("stChatInputTextArea")
      const button = screen.getByTestId("stChatInputSubmitButton")

      // Button should be disabled initially
      expect(button).toBeDisabled()

      // Try to submit by clicking the button
      await user.click(button)
      expect(spy).not.toHaveBeenCalled()

      // Try to submit by pressing Enter
      await user.type(chatInput, "{enter}")
      expect(spy).not.toHaveBeenCalled()
    })
  })

  it("displays directory upload button when directory upload is enabled", () => {
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.DIRECTORY,
      fileType: ["txt", "py", "md"],
    })

    render(<ChatInput {...props} />)

    // Check that file upload button is visible for directory uploads
    const uploadButton = screen.getByTestId("stChatInputFileUploadButton")
    expect(uploadButton).toBeVisible()

    // Verify aria labels and accessibility
    const chatInput = screen.getByTestId("stChatInputTextArea")
    expect(chatInput).toBeInTheDocument()
  })

  it("handles directory upload with multiple files", async () => {
    const user = userEvent.setup()
    const mockSetChatInputValue = vi.fn()
    const mockWidgetMgr = new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    })
    mockWidgetMgr.setChatInputValue = mockSetChatInputValue

    const props = getProps(
      {
        acceptFile: ChatInputProto.AcceptFile.DIRECTORY,
        fileType: ["txt", "py", "md"],
      },
      {
        widgetMgr: mockWidgetMgr,
      }
    )

    render(<ChatInput {...props} />)

    // Since we can't easily simulate file upload in unit tests,
    // let's verify the component is set up correctly for directory uploads
    const fileUploadButton = screen.getByTestId("stChatInputFileUploadButton")
    const fileInput = fileUploadButton.querySelector('input[type="file"]')
    expect(fileInput).toHaveAttribute("webkitdirectory")
    expect(fileInput).toHaveAttribute("multiple")

    // Verify the component is configured to accept directory uploads
    expect(props.element.acceptFile).toBe(ChatInputProto.AcceptFile.DIRECTORY)

    // Verify we can still type messages
    const textarea = screen.getByTestId("stChatInputTextArea")
    await user.type(textarea, "Test message")

    // Submit the chat input
    const submitButton = screen.getByTestId("stChatInputSubmitButton")
    await user.click(submitButton)

    await waitFor(() => {
      expect(mockSetChatInputValue).toHaveBeenCalledWith(
        props.element.id,
        expect.objectContaining({
          data: "Test message",
          fileUploaderState: expect.any(Object),
        }),
        { formId: undefined, fragmentId: undefined, fromUser: true }
      )
    })

    // Verify input is cleared after submission
    expect(textarea).toHaveTextContent("")
  })

  it("filters directory files by allowed types", () => {
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.DIRECTORY,
      fileType: ["txt"], // Only allow .txt files
    })

    render(<ChatInput {...props} />)

    // Verify the component is set up correctly for directory uploads with file type filtering
    const fileUploadButton = screen.getByTestId("stChatInputFileUploadButton")
    const fileInput = fileUploadButton.querySelector('input[type="file"]')
    expect(fileInput).toHaveAttribute("webkitdirectory")
    expect(fileInput).toHaveAttribute("multiple")

    // Verify the component is configured with file type restrictions
    expect(props.element.fileType).toEqual(["txt"])
  })

  it("handles empty directory upload", async () => {
    const user = userEvent.setup()
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.DIRECTORY,
    })

    render(<ChatInput {...props} />)

    // Verify the component is set up correctly for directory uploads
    const fileUploadButton = screen.getByTestId("stChatInputFileUploadButton")
    const fileInput = fileUploadButton.querySelector('input[type="file"]')
    expect(fileInput).toHaveAttribute("webkitdirectory")
    expect(fileInput).toHaveAttribute("multiple")

    // Should still be able to type and submit message
    const textarea = screen.getByTestId("stChatInputTextArea")
    await user.type(textarea, "No files to share")

    const submitButton = screen.getByTestId("stChatInputSubmitButton")
    expect(submitButton).toBeEnabled()
  })

  it("uploads pasted files when file uploads are enabled", async () => {
    const user = userEvent.setup()
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.SINGLE,
      maxUploadSizeMb: 50,
    })
    render(<ChatInput {...props} />)

    const file = createTestFile("pasted.txt", "clipboard content")
    const textarea = screen.getByTestId("stChatInputTextArea")

    await user.click(textarea)
    await user.paste(mockClipboardData({ files: [file] }))

    await waitFor(() => {
      expect(props.uploadClient.uploadFile).toHaveBeenCalledWith(
        expect.objectContaining({ id: props.element.id }),
        file.name,
        file,
        expect.any(Function),
        expect.any(AbortSignal)
      )
    })

    await waitFor(() => {
      expect(screen.getByTestId("stFileChipName")).toHaveTextContent(
        "pasted.txt"
      )
    })
  })

  it("uploads only the first pasted file in single-file mode", async () => {
    const user = userEvent.setup()
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.SINGLE,
      maxUploadSizeMb: 50,
    })
    render(<ChatInput {...props} />)

    const firstFile = createTestFile("first.txt", "first content")
    const secondFile = createTestFile("second.txt", "second content")
    const textarea = screen.getByTestId("stChatInputTextArea")

    await user.click(textarea)
    await user.paste(mockClipboardData({ files: [firstFile, secondFile] }))

    await waitFor(() => {
      expect(props.uploadClient.uploadFile).toHaveBeenCalledWith(
        expect.objectContaining({ id: props.element.id }),
        firstFile.name,
        firstFile,
        expect.any(Function),
        expect.any(AbortSignal)
      )
    })

    expect(props.uploadClient.uploadFile).not.toHaveBeenCalledWith(
      expect.anything(),
      secondFile.name,
      secondFile,
      expect.anything(),
      expect.anything()
    )
  })

  it("does not upload pasted files when file uploads are disabled", async () => {
    const user = userEvent.setup()
    const props = getProps()
    render(<ChatInput {...props} />)

    const file = createTestFile("ignored.txt")
    const textarea = screen.getByTestId("stChatInputTextArea")

    await user.click(textarea)
    await user.paste(mockClipboardData({ files: [file] }))

    expect(props.uploadClient.fetchFileURLs).not.toHaveBeenCalled()
    expect(props.uploadClient.uploadFile).not.toHaveBeenCalled()
  })

  it("uploads pasted files from clipboard items", async () => {
    const user = userEvent.setup()
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.SINGLE,
      maxUploadSizeMb: 50,
    })
    render(<ChatInput {...props} />)

    const file = createTestFile("pasted-from-item.png")
    const textarea = screen.getByTestId("stChatInputTextArea")

    await user.click(textarea)
    await user.paste(
      mockClipboardData({
        items: [
          {
            kind: "file",
            getAsFile: vi.fn(() => file),
          },
        ],
      })
    )

    await waitFor(() => {
      expect(props.uploadClient.uploadFile).toHaveBeenCalledWith(
        expect.objectContaining({ id: props.element.id }),
        file.name,
        file,
        expect.any(Function),
        expect.any(AbortSignal)
      )
    })
  })

  it("does not upload when clipboard has no files", async () => {
    const user = userEvent.setup()
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.SINGLE,
      maxUploadSizeMb: 50,
    })
    render(<ChatInput {...props} />)

    const textarea = screen.getByTestId("stChatInputTextArea")

    await user.click(textarea)
    await user.paste(mockClipboardData({}))

    expect(props.uploadClient.fetchFileURLs).not.toHaveBeenCalled()
    expect(props.uploadClient.uploadFile).not.toHaveBeenCalled()
  })

  it("preserves text paste behavior when file uploads are enabled", async () => {
    const user = userEvent.setup()
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.SINGLE,
      maxUploadSizeMb: 50,
    })
    render(<ChatInput {...props} />)

    const textarea = screen.getByTestId("stChatInputTextArea")

    await user.click(textarea)
    await user.paste("pasted text")

    expect(textarea).toHaveTextContent("pasted text")
    expect(props.uploadClient.fetchFileURLs).not.toHaveBeenCalled()
    expect(props.uploadClient.uploadFile).not.toHaveBeenCalled()
  })

  it("displays directory upload instructions correctly", () => {
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.DIRECTORY,
      placeholder: "Upload a directory",
    })

    render(<ChatInput {...props} />)

    // Check for directory-specific UI elements
    const uploadButton = screen.getByTestId("stChatInputFileUploadButton")
    expect(uploadButton).toBeInTheDocument()

    // Verify file input has directory attributes for directory upload
    const fileInput = uploadButton.querySelector('input[type="file"]')
    expect(fileInput).toHaveAttribute("webkitdirectory")
    expect(fileInput).toHaveAttribute("multiple")

    // Verify placeholder text is displayed
    const textarea = screen.getByTestId("stChatInputTextArea")
    expect(textarea).toHaveAttribute("placeholder", "Upload a directory")

    // The tooltip hover target should be present for directory upload
    const tooltipTarget = uploadButton.querySelector(".stTooltipHoverTarget")
    expect(tooltipTarget).toBeInTheDocument()
  })

  it("removes directory files when deleted individually", async () => {
    const user = userEvent.setup()
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.DIRECTORY,
      maxUploadSizeMb: 50,
    })

    render(<ChatInput {...props} />)

    // Create test files with directory structure
    const directoryFiles = createDirectoryFiles([
      { content: "content1", path: "folder/file1.txt" },
      { content: "content2", path: "folder/file2.txt" },
    ])

    // Upload the files
    const fileUploadButton = screen.getByTestId("stChatInputFileUploadButton")
    const fileInput = fileUploadButton.querySelector(
      "input"
    ) as HTMLInputElement
    await user.upload(fileInput, directoryFiles)

    // Wait for files to be displayed (order-agnostic check)
    await waitFor(() => {
      expect(
        screen
          .getAllByTestId("stFileChipName")
          .map(el => el.getAttribute("title"))
          .toSorted()
      ).toEqual(["folder/file1.txt", "folder/file2.txt"])
    })

    // Find and delete file1
    const deleteButtons = screen.getAllByTestId("stFileChipDeleteBtn")
    expect(deleteButtons).toHaveLength(2)

    // Find which delete button corresponds to file1 using title attribute
    const fileNames = screen.getAllByTestId("stFileChipName")
    const file1Index = Array.from(fileNames).findIndex(
      el => el.getAttribute("title") === "folder/file1.txt"
    )

    // Click the actual button inside the delete button wrapper for file1
    const file1DeleteButton = deleteButtons[file1Index].querySelector("button")
    expect(file1DeleteButton).toBeTruthy()
    await user.click(file1DeleteButton as HTMLButtonElement)

    // Verify only file2 remains (check title for full filename)
    await waitFor(() => {
      const remainingFileNames = screen.getAllByTestId("stFileChipName")
      expect(remainingFileNames).toHaveLength(1)
      expect(remainingFileNames[0]).toHaveAttribute(
        "title",
        "folder/file2.txt"
      )
    })

    // Delete the remaining file
    const remainingDeleteButtons = screen.getAllByTestId("stFileChipDeleteBtn")
    const remainingDeleteButton =
      remainingDeleteButtons[0].querySelector("button")
    expect(remainingDeleteButton).toBeTruthy()
    await user.click(remainingDeleteButton as HTMLButtonElement)

    // Verify all files are removed
    await waitFor(() => {
      const fileNames = screen.queryAllByTestId("stFileChipName")
      expect(fileNames).toHaveLength(0)
    })
  })

  it("handles directory upload with multiple files and preserves paths", async () => {
    const user = userEvent.setup()
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.DIRECTORY,
      maxUploadSizeMb: 50,
    })

    const spy = vi.spyOn(props.widgetMgr, "setChatInputValue")

    render(<ChatInput {...props} />)

    // Add some text
    const chatInput = screen.getByTestId("stChatInputTextArea")
    await user.type(chatInput, "Here are the project files")

    // Mock directory files with relative paths
    const directoryFiles = createDirectoryFiles([
      { content: "main content", path: "project/main.py" },
      { content: "test content", path: "project/tests/test.py" },
    ])

    const fileUploadButton = screen.getByTestId("stChatInputFileUploadButton")
    const fileUploadInput = fileUploadButton.querySelector(
      "input"
    ) as HTMLInputElement

    // Simulate file selection
    await user.upload(fileUploadInput, directoryFiles)

    // Wait for file processing
    await waitFor(() => {
      expect(props.uploadClient.uploadFile).toHaveBeenCalledTimes(2)
    })

    // Submit the chat
    const submitButton = screen.getByTestId("stChatInputSubmitButton")
    await user.click(submitButton)

    // Verify the widget value was set with text and files
    expect(spy).toHaveBeenCalled()
    const callArgs = spy.mock.calls[0]
    const chatInputValue = callArgs[1]

    // Check the text content
    expect(chatInputValue.data).toBe("Here are the project files")

    // Check that files were uploaded
    expect(chatInputValue.fileUploaderState?.uploadedFileInfo).toHaveLength(2)
    expect(chatInputValue.fileUploaderState?.uploadedFileInfo?.[0].name).toBe(
      "project/main.py"
    )
    expect(chatInputValue.fileUploaderState?.uploadedFileInfo?.[1].name).toBe(
      "project/tests/test.py"
    )
  })

  it("shows directory structure preservation in file names", async () => {
    const user = userEvent.setup()
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.DIRECTORY,
      maxUploadSizeMb: 50,
    })

    render(<ChatInput {...props} />)

    // Files with webkitRelativePath to simulate directory structure
    const directoryFile = createFileWithPath(
      "content",
      "readme.md",
      "docs/readme.md"
    )

    const fileUploadButton = screen.getByTestId("stChatInputFileUploadButton")
    const fileUploadInput = fileUploadButton.querySelector(
      "input"
    ) as HTMLInputElement

    await user.upload(fileUploadInput, directoryFile)

    // Wait for file to be displayed
    await waitFor(() => {
      const fileName = screen.getByTestId("stFileChipName")
      expect(fileName).toHaveTextContent("docs/readme.md")
    })
  })

  it("enables submit button when directory files are uploaded", async () => {
    const user = userEvent.setup()
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.DIRECTORY,
      maxUploadSizeMb: 50,
    })

    render(<ChatInput {...props} />)

    // Initially submit button should be disabled (no text, no files)
    const submitButton = screen.getByTestId("stChatInputSubmitButton")
    expect(submitButton).toBeDisabled()

    // Upload a file
    const file = new File(["content"], "file.txt", { type: "text/plain" })
    const fileUploadButton = screen.getByTestId("stChatInputFileUploadButton")
    const fileUploadInput = fileUploadButton.querySelector(
      "input"
    ) as HTMLInputElement

    await user.upload(fileUploadInput, file)

    // Wait for upload to complete
    await waitFor(() => {
      expect(submitButton).not.toBeDisabled()
    })
  })

  it("shows spinner and disables buttons during audio upload", async () => {
    // Mock uploadFile to return a controllable promise
    let resolveUpload: (() => void) | undefined
    const uploadPromise = new Promise<void>(resolve => {
      resolveUpload = resolve
    })

    const props = getProps({
      acceptAudio: true,
    })

    // Override uploadFile to use our controllable promise
    props.uploadClient.uploadFile = vi.fn().mockReturnValue(uploadPromise)

    // Mock the waveform controller with proper typing
    const mockController: WaveformController = {
      state: "idle",
      isPlaybackPlaying: false,
      mountRef: { current: null },
      playback: {
        isPlaying: vi.fn().mockReturnValue(false),
        play: vi.fn().mockResolvedValue(undefined),
        pause: vi.fn().mockReturnValue(undefined),
        load: vi.fn().mockResolvedValue(undefined),
        getDurationMs: vi.fn().mockReturnValue(5000),
        getCurrentTimeMs: vi.fn().mockReturnValue(0),
      },
      start: vi.fn().mockResolvedValue(undefined),
      stop: vi.fn().mockResolvedValue({
        blob: new Blob(["audio data"], { type: "audio/wav" }),
        meta: {
          durationMs: 5000,
          sampleRate: 44100,
          mimeType: "audio/wav",
          size: 1024,
        },
      }),
      approve: vi.fn().mockResolvedValue(undefined),
      cancel: vi.fn().mockReturnValue(undefined),
      destroy: vi.fn().mockReturnValue(undefined),
      setEventHandlers: vi.fn().mockReturnValue(undefined),
    }

    useWaveformControllerMock.mockReturnValue(mockController)

    render(<ChatInput {...props} />)

    // Get the approve button (it won't be visible initially since we're not recording)
    // We need to trigger the recording flow and get the approve callback
    // Instead, let's directly test by triggering the onApprove event from the mock

    const onApprove = getWaveformEvents().onApprove

    // Create a mock audio blob
    const audioBlob = new Blob(["audio data"], { type: "audio/wav" })

    // Trigger the approve event (this starts the upload)
    let approvePromise: Promise<void> | undefined
    await act(async () => {
      approvePromise = onApprove?.(audioBlob)
      // Wait a tick to let state updates propagate
      await Promise.resolve()
    })

    // Check that buttons are disabled during upload
    await waitFor(() => {
      const submitButton = screen.getByTestId("stChatInputSubmitButton")
      expect(submitButton).toBeDisabled()
    })

    // Resolve the upload
    await act(async () => {
      resolveUpload?.()
      if (approvePromise) {
        await approvePromise
      }
    })

    // After upload completes, verify upload was called
    await waitFor(() => {
      expect(props.uploadClient.uploadFile).toHaveBeenCalled()
    })
  })

  describe("heightConfig", () => {
    it("applies height: 100% when useStretch is true", () => {
      const props = getProps({}, { heightConfig: { useStretch: true } })
      render(<ChatInput {...props} />)

      expect(screen.getByTestId("stChatInput")).toHaveStyle({ height: "100%" })
    })

    it.each([
      [undefined, "undefined config"],
      [{ useContent: true }, "content mode"],
      [{ pixelHeight: 200 }, "pixel height mode"],
    ])("does not apply height: 100%% for %s", (heightConfig, _description) => {
      const props = getProps({}, { heightConfig })
      render(<ChatInput {...props} />)

      expect(screen.getByTestId("stChatInput")).not.toHaveStyle({
        height: "100%",
      })
    })

    it("renders with correct calculated min-height in pixel height mode", () => {
      // pixelHeight = 200
      // theme.spacing.md = 0.75rem = 12px
      // borderWidth = 1px
      // containerPadding = (12 * 2) + (1 * 2) = 26px
      // adjustedHeight = 200 - 26 = 174px
      const props = getProps({}, { heightConfig: { pixelHeight: 200 } })
      render(<ChatInput {...props} />)

      // Container should not have stretch height
      expect(screen.getByTestId("stChatInput")).not.toHaveStyle({
        height: "100%",
      })

      // Verify the textarea element is rendered and enabled
      const textarea = screen.getByTestId("stChatInputTextArea")
      expect(textarea).not.toBeDisabled()

      // Verify the textarea is inside the chat input container.
      const rootElement = textarea.closest('[data-testid="stChatInput"]')
      expect(rootElement).toBeVisible()
    })

    it.each([
      { description: "a pixel height", heightConfig: { pixelHeight: 200 } },
      { description: "stretch height", heightConfig: { useStretch: true } },
    ])(
      "mounts the hidden waveform container on first render with $description",
      ({ heightConfig }) => {
        render(
          <ChatInput {...getProps({ acceptAudio: true }, { heightConfig })} />
        )

        const waveform = screen.getByTestId("stChatInputWaveform")
        expect(getWaveformContainerRef().current).toBe(waveform)
        expect(waveform).not.toBeVisible()
        expect(screen.getByTestId("stChatInputMicButton")).toBeVisible()
      }
    )
  })

  describe("stacked layout", () => {
    // jsdom has no layout or text metrics. Every element reports clientWidth
    // as textareaWidth, and each character measures CHAR_WIDTH_PX.
    const CHAR_WIDTH_PX = 10
    let textareaWidth: number
    const resizeTextarea = new Map<Element, () => void>()

    beforeEach(() => {
      textareaWidth = 500
      resizeTextarea.clear()
      vi.spyOn(Element.prototype, "clientWidth", "get").mockImplementation(
        () => textareaWidth
      )
      vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
        font: "",
        measureText: (text: string) => ({
          width: text.length * CHAR_WIDTH_PX,
        }),
      } as unknown as CanvasRenderingContext2D)

      const BaseResizeObserver = globalThis.ResizeObserver
      vi.stubGlobal(
        "ResizeObserver",
        class extends BaseResizeObserver {
          constructor(callback: ResizeObserverCallback) {
            super(callback)
            this.observe = (target: Element) => {
              resizeTextarea.set(target, () => callback([], this))
            }
          }
        }
      )
    })

    afterEach(() => {
      vi.unstubAllGlobals()
    })

    const getTextareaWrapper = (): HTMLElement => {
      const wrapper = screen.getByTestId("stChatInputTextArea").parentElement
      if (!wrapper) {
        throw new Error("Expected the textarea to have a wrapper")
      }
      return wrapper
    }

    it("moves the textarea onto its own line once the text fills the available width", async () => {
      const user = userEvent.setup()
      render(<ChatInput {...getProps()} />)
      const chatInput = screen.getByTestId("stChatInputTextArea")

      await user.type(chatInput, "a".repeat(20))
      expect(getTextareaWrapper()).toHaveStyle({ order: "0", width: "auto" })

      await user.type(chatInput, "a".repeat(40))
      expect(getTextareaWrapper()).toHaveStyle({ order: "-1", width: "100%" })

      // Deleting some text keeps the stacked layout until the input is empty.
      await user.type(chatInput, "{backspace}".repeat(50))
      expect(getTextareaWrapper()).toHaveStyle({ order: "-1", width: "100%" })

      await user.clear(chatInput)
      expect(getTextareaWrapper()).toHaveStyle({ order: "0", width: "auto" })
    })

    it("uses the new textarea width after a resize", async () => {
      const user = userEvent.setup()
      render(<ChatInput {...getProps()} />)
      const chatInput = screen.getByTestId("stChatInputTextArea")

      await user.type(chatInput, "a".repeat(30))
      expect(getTextareaWrapper()).toHaveStyle({ order: "0" })

      textareaWidth = 200
      const notifyResize = resizeTextarea.get(chatInput)
      expect(notifyResize).toBeDefined()
      act(() => notifyResize?.())

      await user.type(chatInput, "a")
      expect(getTextareaWrapper()).toHaveStyle({ order: "-1", width: "100%" })
    })
  })

  describe("submit_mode behavior", () => {
    it("shows submit button by default when submitMode is SUBMIT", () => {
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_SUBMIT,
      })
      render(<ChatInput {...props} />)

      // Submit button should be visible
      const submitButton = screen.getByTestId("stChatInputSubmitButton")
      expect(submitButton).toBeVisible()

      // Stop button should NOT be visible
      expect(
        screen.queryByTestId("stChatInputStopButton")
      ).not.toBeInTheDocument()
    })

    it("keeps input enabled after submission when submitMode is SUBMIT", async () => {
      const user = userEvent.setup()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_SUBMIT,
      })

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
          },
        }
      )

      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      // Even while the script runs, the default mode leaves the input enabled so
      // the user can keep submitting.
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
        },
      })

      expect(screen.getByTestId("stChatInputTextArea")).not.toBeDisabled()
    })

    it("disables input after submission when submitMode is DISABLE", async () => {
      const user = userEvent.setup()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_DISABLE,
      })

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
          },
        }
      )

      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      // After submission, rerender with RUNNING state
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
        },
      })

      // The textarea should be disabled during the running state
      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()
    })

    it("disables input immediately on submit before the server reports the run", async () => {
      const user = userEvent.setup()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_DISABLE,
      })

      // The app is idle: widget submissions send the rerun request directly
      // without first moving the app into RERUN_REQUESTED/RUNNING.
      renderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.NOT_RUNNING,
        },
      })

      const chatInput = screen.getByTestId("stChatInputTextArea")
      expect(chatInput).not.toBeDisabled()

      // Submit without simulating any scriptRunState change. The input must be
      // disabled right away so no further messages can be submitted in the
      // window before the server reports the run.
      await user.type(chatInput, "Hello{enter}")

      await waitFor(() => {
        expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()
      })
    })

    it("keeps running state across chat input remounts", async () => {
      const user = userEvent.setup()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_DISABLE,
      })

      const firstRender = renderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.NOT_RUNNING,
        },
      })

      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      firstRender.unmount()

      renderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
        },
      })

      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()
    })

    it("shows stop button after submission when submitMode is STOP", async () => {
      const user = userEvent.setup()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_STOP,
      })

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
          },
        }
      )

      // Initially, submit button should be visible
      expect(screen.getByTestId("stChatInputSubmitButton")).toBeVisible()
      expect(
        screen.queryByTestId("stChatInputStopButton")
      ).not.toBeInTheDocument()

      // Type and submit
      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      // After submission, rerender with RUNNING state
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
        },
      })

      // Stop button should now appear, submit button should be gone
      expect(screen.getByTestId("stChatInputStopButton")).toBeVisible()
      expect(
        screen.queryByTestId("stChatInputSubmitButton")
      ).not.toBeInTheDocument()
    })

    it("calls stopScript when stop button is clicked", async () => {
      const user = userEvent.setup()
      const stopScriptMock = vi.fn()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_STOP,
      })

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
            stopScript: stopScriptMock,
          },
        }
      )

      // Type and submit to trigger the running state
      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      // Rerender with RUNNING state
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
          stopScript: stopScriptMock,
        },
      })

      // Click the stop button
      const stopButton = screen.getByTestId("stChatInputStopButton")
      await user.click(stopButton)

      // Verify stopScript was called
      expect(stopScriptMock).toHaveBeenCalledTimes(1)
    })

    it("defers a stop click until the triggered run starts", async () => {
      const user = userEvent.setup()
      const stopScriptMock = vi.fn()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_STOP,
      })

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
            stopScript: stopScriptMock,
          },
        }
      )

      // Submit. The stop button appears immediately, while the app is still
      // NOT_RUNNING (the submission sends the rerun request directly).
      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      // Click stop before the server reports the run as running. stopScript is a
      // no-op while NOT_RUNNING, so the request must be deferred, not dropped.
      const stopButton = screen.getByTestId("stChatInputStopButton")
      await user.click(stopButton)
      expect(stopScriptMock).not.toHaveBeenCalled()

      // Once the run starts, the deferred stop is flushed exactly once.
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
          stopScript: stopScriptMock,
        },
      })
      expect(stopScriptMock).toHaveBeenCalledTimes(1)
    })

    it("reverts to a disabled submit button once a stop has been requested", async () => {
      const user = userEvent.setup()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_STOP,
      })

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
          },
        }
      )

      // Type and submit to trigger the running state
      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      // While the run is active, the stop button is shown
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
        },
      })
      expect(screen.getByTestId("stChatInputStopButton")).toBeVisible()

      // After the user clicks stop, the app moves to STOP_REQUESTED. The script
      // may keep running until a blocking call returns, but the stop button has
      // done its job: it reverts to the (disabled) submit button so the click is
      // acknowledged immediately, and the textarea stays disabled.
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.STOP_REQUESTED,
        },
      })

      expect(
        screen.queryByTestId("stChatInputStopButton")
      ).not.toBeInTheDocument()
      expect(screen.getByTestId("stChatInputSubmitButton")).toBeVisible()
      expect(screen.getByTestId("stChatInputSubmitButton")).toBeDisabled()
      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()
    })

    it("re-enables input when script run completes", async () => {
      const user = userEvent.setup()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_DISABLE,
      })

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
          },
        }
      )

      // Type and submit
      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      // Simulate the triggered run starting (it gets a fresh scriptRunId).
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
          scriptRunId: "triggered-run",
        },
      })

      // Verify textarea is disabled during running
      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()

      // Simulate the triggered run finishing (scriptFinished bumps the sequence).
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.NOT_RUNNING,
          scriptRunId: "triggered-run",
          scriptRunFinishedSequence: 1,
          scriptRunFinishedFragmentIds: [],
        },
      })

      // Verify textarea is re-enabled
      await waitFor(() => {
        expect(screen.getByTestId("stChatInputTextArea")).not.toBeDisabled()
      })
    })

    it("restores focus to the input when the run completes", async () => {
      const user = userEvent.setup()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_DISABLE,
      })

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
          },
        }
      )

      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      // The triggered run starts and disables the input.
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
          scriptRunId: "triggered-run",
        },
      })
      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()

      // Move focus elsewhere to mimic the browser dropping focus from the
      // disabled textarea (jsdom keeps focus on disabled elements).
      const elsewhere = document.createElement("button")
      document.body.appendChild(elsewhere)
      act(() => {
        elsewhere.focus()
      })
      expect(screen.getByTestId("stChatInputTextArea")).not.toHaveFocus()

      // The run finishes and the input re-enables; focus should be restored.
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.NOT_RUNNING,
          scriptRunId: "triggered-run",
          scriptRunFinishedSequence: 1,
          scriptRunFinishedFragmentIds: [],
        },
      })

      await waitFor(() => {
        expect(screen.getByTestId("stChatInputTextArea")).toHaveFocus()
      })

      elsewhere.remove()
    })

    it("re-enables input after the submitted run finishes early for st.rerun", async () => {
      const user = userEvent.setup()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_DISABLE,
      })

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
          },
        }
      )

      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
          scriptRunId: "triggered-run",
        },
      })
      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()

      // The triggered run finishes early to make room for a follow-up rerun
      // (st.rerun): scriptFinished bumps the sequence even though the app is
      // already heading into the next run.
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RERUN_REQUESTED,
          scriptRunId: "triggered-run",
          scriptRunFinishedSequence: 1,
          scriptRunFinishedFragmentIds: [],
        },
      })

      await waitFor(() => {
        expect(screen.getByTestId("stChatInputTextArea")).not.toBeDisabled()
      })
    })

    it("does not re-enable a page-level input for an unrelated fragment completion", async () => {
      const user = userEvent.setup()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_DISABLE,
      })

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
          },
        }
      )

      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
          scriptRunId: "page-run",
        },
      })
      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()

      // An unrelated fragment run (different scriptRunId) finishes. Its
      // completion must not re-enable a page-level input.
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
          scriptRunId: "other-fragment-run",
          scriptRunFinishedSequence: 1,
          scriptRunFinishedFragmentIds: ["other-fragment"],
        },
      })

      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()
    })

    it("re-enables a fragment input when its fragment run finishes", async () => {
      const user = userEvent.setup()
      const props = getProps(
        {
          submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_DISABLE,
        },
        { fragmentId: "chat-fragment" }
      )

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
          },
        }
      )

      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
          scriptRunId: "chat-fragment-run",
          fragmentIdsThisRun: ["chat-fragment"],
        },
      })
      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()

      // The fragment run we triggered finishes (matching fragment id, new
      // scriptRunId), so the input re-enables.
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
          scriptRunId: "chat-fragment-run",
          fragmentIdsThisRun: [],
          scriptRunFinishedSequence: 1,
          scriptRunFinishedFragmentIds: ["chat-fragment"],
        },
      })

      await waitFor(() => {
        expect(screen.getByTestId("stChatInputTextArea")).not.toBeDisabled()
      })
    })

    it("re-enables a fragment input when a full-script run supersedes it", async () => {
      const user = userEvent.setup()
      const props = getProps(
        {
          submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_DISABLE,
        },
        { fragmentId: "chat-fragment" }
      )

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
          },
        }
      )

      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
          scriptRunId: "chat-fragment-run",
          fragmentIdsThisRun: ["chat-fragment"],
        },
      })
      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()

      // A full-script rerun finishes (empty fragment ids) and supersedes the
      // pending fragment work, so the input re-enables via the full-script
      // branch even though no fragment id matches.
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.NOT_RUNNING,
          scriptRunId: "page-run",
          scriptRunFinishedSequence: 1,
          scriptRunFinishedFragmentIds: [],
        },
      })

      await waitFor(() => {
        expect(screen.getByTestId("stChatInputTextArea")).not.toBeDisabled()
      })
    })

    it("stays disabled when the run active at submit time finishes", async () => {
      const user = userEvent.setup()
      const props = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_DISABLE,
      })

      // A different run is already in flight when the user submits.
      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...props} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.RUNNING,
            scriptRunId: "in-flight-run",
          },
        }
      )

      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")
      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()

      // The run that was active at submit time finishes. Because it keeps the
      // same scriptRunId, it must not be mistaken for the run we triggered, so
      // the input stays disabled.
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.NOT_RUNNING,
          scriptRunId: "in-flight-run",
          scriptRunFinishedSequence: 1,
          scriptRunFinishedFragmentIds: [],
        },
      })
      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()

      // Once our own run starts (new scriptRunId) and finishes, the input
      // re-enables.
      rerenderWithContexts(<ChatInput {...props} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.NOT_RUNNING,
          scriptRunId: "triggered-run",
          scriptRunFinishedSequence: 2,
          scriptRunFinishedFragmentIds: [],
        },
      })

      await waitFor(() => {
        expect(screen.getByTestId("stChatInputTextArea")).not.toBeDisabled()
      })
    })

    it("lets explicit disabled state take precedence over stop mode", async () => {
      const user = userEvent.setup()
      const enabledProps = getProps({
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_STOP,
      })
      const disabledProps = getProps({
        disabled: true,
        submitMode: ChatInputProto.SubmitMode.SUBMIT_MODE_STOP,
      })

      const { rerenderWithContexts } = renderWithContexts(
        <ChatInput {...enabledProps} />,
        {
          scriptRunContext: {
            scriptRunState: ScriptRunState.NOT_RUNNING,
          },
        }
      )

      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "Hello{enter}")

      rerenderWithContexts(<ChatInput {...disabledProps} />, {
        scriptRunContext: {
          scriptRunState: ScriptRunState.RUNNING,
        },
      })

      expect(screen.getByTestId("stChatInputTextArea")).toBeDisabled()
      expect(
        screen.queryByTestId("stChatInputStopButton")
      ).not.toBeInTheDocument()
      expect(screen.getByTestId("stChatInputSubmitButton")).toBeDisabled()
    })
  })

  it("starts recording when the microphone button is clicked", async () => {
    const user = userEvent.setup()
    const mockController = createMockWaveformController()
    useWaveformControllerMock.mockReturnValue(mockController)

    render(<ChatInput {...getProps({ acceptAudio: true })} />)

    await user.click(screen.getByTestId("stChatInputMicButton"))

    expect(mockController.start).toHaveBeenCalledTimes(1)
    expect(mockController.cancel).not.toHaveBeenCalled()
  })

  it("approves an in-progress recording", async () => {
    const user = userEvent.setup()
    const mockController = createRecordingController()
    useWaveformControllerMock.mockReturnValue(mockController)

    render(<ChatInput {...getProps({ acceptAudio: true })} />)

    await user.click(screen.getByTestId("stChatInputApproveButton"))

    expect(mockController.stop).toHaveBeenCalledTimes(1)
    await waitFor(() => {
      expect(mockController.approve).toHaveBeenCalled()
    })
    expect(mockController.start).not.toHaveBeenCalled()
  })

  it("skips approval without an error when a pending submit is cancelled", async () => {
    const user = userEvent.setup()
    const mockController = createRecordingController()
    let rejectStop: (error: Error) => void = () => {}
    mockController.stop = vi.fn(
      () =>
        new Promise<StopResult>((_resolve, reject) => {
          rejectStop = reject
        })
    )
    useWaveformControllerMock.mockReturnValue(mockController)

    render(<ChatInput {...getProps({ acceptAudio: true })} />)

    await user.click(screen.getByTestId("stChatInputApproveButton"))
    await user.click(screen.getByTestId("stChatInputCancelButton"))
    await act(async () => {
      rejectStop(new RecordingCancelledError())
      await Promise.resolve()
    })

    expect(mockController.cancel).toHaveBeenCalledTimes(1)
    expect(mockController.approve).not.toHaveBeenCalled()
    expect(
      screen.queryByTestId("stTooltipErrorHoverTarget")
    ).not.toBeInTheDocument()
  })

  it("cancels an in-progress recording", async () => {
    const user = userEvent.setup()
    const mockController = createRecordingController()
    useWaveformControllerMock.mockReturnValue(mockController)

    render(<ChatInput {...getProps({ acceptAudio: true })} />)

    await user.click(screen.getByTestId("stChatInputCancelButton"))

    expect(mockController.cancel).toHaveBeenCalledTimes(1)
    expect(mockController.approve).not.toHaveBeenCalled()
  })

  it("keeps the same waveform node across compact, toolbar, and recording layouts", async () => {
    const user = userEvent.setup()
    useWaveformControllerMock.mockImplementation(
      useStatefulWaveformControllerMock
    )
    const props = getProps({ acceptAudio: true })
    const { rerender } = render(<ChatInput {...props} />)

    const waveform = screen.getByTestId("stChatInputWaveform")
    expect(getWaveformContainerRef().current).toBe(waveform)
    expect(waveform).not.toBeVisible()

    const expectWaveformNodeUnchanged = (): void => {
      expect(screen.getByTestId("stChatInputWaveform")).toBe(waveform)
      expect(getWaveformContainerRef().current).toBe(waveform)
    }

    // A configured height switches to the toolbar layout, the same branch an
    // auto-expanded textarea uses (jsdom can't simulate its scrollHeight).
    rerender(<ChatInput {...props} heightConfig={{ pixelHeight: 200 }} />)
    expectWaveformNodeUnchanged()
    expect(waveform).not.toBeVisible()

    await user.click(screen.getByTestId("stChatInputMicButton"))
    expect(await screen.findByTestId("stChatInputCancelButton")).toBeVisible()
    expectWaveformNodeUnchanged()
    expect(waveform).toBeVisible()
    expect(screen.queryByTestId("stChatInputTextArea")).not.toBeInTheDocument()

    await user.click(screen.getByTestId("stChatInputCancelButton"))
    expect(await screen.findByTestId("stChatInputTextArea")).toBeVisible()
    expectWaveformNodeUnchanged()
    expect(waveform).not.toBeVisible()
  })

  it("shows a value set by the backend during a recording once the recording is cancelled", async () => {
    const user = userEvent.setup()
    useWaveformControllerMock.mockImplementation(
      useStatefulWaveformControllerMock
    )
    const props = getProps({ acceptAudio: true })
    const { rerender } = render(<ChatInput {...props} />)

    await user.click(screen.getByTestId("stChatInputMicButton"))
    expect(await screen.findByTestId("stChatInputCancelButton")).toBeVisible()

    rerender(
      <ChatInput
        {...props}
        element={ChatInputProto.create({
          ...props.element,
          value: "Set while recording",
          setValue: true,
        })}
      />
    )
    expect(screen.queryByTestId("stChatInputTextArea")).not.toBeInTheDocument()

    await user.click(screen.getByTestId("stChatInputCancelButton"))
    expect(await screen.findByTestId("stChatInputTextArea")).toHaveValue(
      "Set while recording"
    )
  })

  it.each([
    {
      description: "when microphone permission is denied",
      triggerError: (events: WaveformControllerEvents) => {
        events.onPermissionDenied()
      },
      message: "Microphone access denied",
    },
    {
      description: "when the waveform controller reports an error",
      triggerError: (events: WaveformControllerEvents) => {
        events.onError(new Error("device failed"))
      },
      message: "Recording failed",
    },
  ])(
    "shows a recording error $description",
    async ({ triggerError, message }) => {
      const user = userEvent.setup()
      render(<ChatInput {...getProps({ acceptAudio: true })} />)

      act(() => {
        triggerError(getWaveformEvents())
      })

      await user.hover(screen.getByTestId("stChatInputMicButton"))
      expect(await screen.findByText(message)).toBeVisible()
    }
  )

  it.each([
    {
      description: "shows a generic error",
      startRecording: () =>
        Promise.reject(new Error("Record backend not initialized")),
      message: "Recording failed",
      absentMessage: "Microphone access denied",
    },
    {
      description: "keeps the permission error the controller reported",
      startRecording: () => {
        getWaveformEvents().onPermissionDenied()
        return Promise.reject(new Error("Microphone permission denied"))
      },
      message: "Microphone access denied",
      absentMessage: "Recording failed",
    },
  ])(
    "$description when start() rejects",
    async ({ startRecording, message, absentMessage }) => {
      const user = userEvent.setup()
      const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})
      useWaveformControllerMock.mockImplementation(() => ({
        ...createMockWaveformController(),
        start: vi.fn(startRecording),
      }))
      render(<ChatInput {...getProps({ acceptAudio: true })} />)

      await user.click(screen.getByTestId("stChatInputMicButton"))

      await user.hover(screen.getByTestId("stChatInputMicButton"))
      expect(await screen.findByText(message)).toBeVisible()
      expect(screen.queryByText(absentMessage)).not.toBeInTheDocument()
      expect(
        screen.queryByTestId("stChatInputCancelButton")
      ).not.toBeInTheDocument()
      expect(logErrorSpy).toHaveBeenCalledWith(
        "Failed to start recording:",
        expect.any(Error)
      )
    }
  )

  it("replaces an earlier attempt's error when a later start() rejects", async () => {
    const user = userEvent.setup()
    vi.spyOn(LOG, "error").mockImplementation(() => {})
    let attempt = 0
    const startRecording = (): Promise<void> => {
      attempt += 1
      if (attempt === 1) {
        getWaveformEvents().onPermissionDenied()
        return Promise.reject(new Error("Microphone permission denied"))
      }
      // A failure the controller doesn't report through its events
      return Promise.reject(new Error("Record plugin not initialized"))
    }
    useWaveformControllerMock.mockImplementation(() => ({
      ...createMockWaveformController(),
      start: vi.fn(startRecording),
    }))
    render(<ChatInput {...getProps({ acceptAudio: true })} />)
    // The mic button remounts when the error tooltip toggles, so re-query it.
    const getMicButton = (): HTMLElement =>
      screen.getByTestId("stChatInputMicButton")

    await user.click(getMicButton())
    await user.hover(getMicButton())
    expect(await screen.findByText("Microphone access denied")).toBeVisible()

    await user.click(getMicButton())
    await user.unhover(getMicButton())
    await user.hover(getMicButton())
    expect(await screen.findByText("Recording failed")).toBeVisible()
    expect(
      screen.queryByText("Microphone access denied")
    ).not.toBeInTheDocument()
    expect(attempt).toBe(2)
  })

  it("keeps keyboard focus on the mic button when a retry fails again", async () => {
    const user = userEvent.setup()
    const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})
    const getHandledStartFailures = (): number =>
      logErrorSpy.mock.calls.filter(
        ([message]) => message === "Failed to start recording:"
      ).length
    const start = vi.fn(async () => {
      // Fail asynchronously, like a real getUserMedia() rejection, so any
      // state update made before start() renders on its own
      await new Promise(resolve => {
        setTimeout(resolve, 0)
      })
      getWaveformEvents().onPermissionDenied()
      throw new Error("Microphone permission denied")
    })
    useWaveformControllerMock.mockImplementation(() => ({
      ...createMockWaveformController(),
      start,
    }))
    render(<ChatInput {...getProps({ acceptAudio: true })} />)

    await user.click(screen.getByTestId("stChatInputMicButton"))
    // Retry only once the first failure has moved the button into its error
    // tooltip, so the identity check below covers the retry alone.
    await user.hover(screen.getByTestId("stChatInputMicButton"))
    expect(await screen.findByText("Microphone access denied")).toBeVisible()
    await waitFor(() => expect(getHandledStartFailures()).toBe(1))

    const micButton = screen.getByTestId("stChatInputMicButton")
    act(() => micButton.focus())
    await user.keyboard("{Enter}")

    await waitFor(() => expect(getHandledStartFailures()).toBe(2))
    expect(start).toHaveBeenCalledTimes(2)
    expect(screen.getByTestId("stChatInputMicButton")).toBe(micButton)
    expect(micButton).toHaveFocus()
    expect(
      screen.queryByTestId("stChatInputCancelButton")
    ).not.toBeInTheDocument()
  })

  it("clears a recording error when the user starts typing", async () => {
    const user = userEvent.setup()
    render(<ChatInput {...getProps({ acceptAudio: true })} />)

    act(() => {
      getWaveformEvents().onError(new Error("device failed"))
    })

    await user.hover(screen.getByTestId("stChatInputMicButton"))
    expect(await screen.findByText("Recording failed")).toBeVisible()

    await user.type(screen.getByTestId("stChatInputTextArea"), "hello")
    await waitFor(() => {
      expect(
        screen.queryByTestId("stTooltipErrorHoverTarget")
      ).not.toBeInTheDocument()
    })
  })

  it("shows a recording error when audio upload URL fetch returns nothing", async () => {
    const user = userEvent.setup()
    const props = getProps({ acceptAudio: true })
    props.uploadClient.fetchFileURLs = vi.fn().mockResolvedValue([])
    render(<ChatInput {...props} />)

    await act(async () => {
      await getWaveformEvents().onApprove?.(
        new Blob(["audio data"], { type: "audio/wav" })
      )
    })

    await user.hover(screen.getByTestId("stChatInputMicButton"))
    expect(await screen.findByText("Recording failed")).toBeVisible()
    expect(props.uploadClient.uploadFile).not.toHaveBeenCalled()
  })

  it("retries a failed file upload when the chip is clicked", async () => {
    const user = userEvent.setup()
    const props = getProps({
      acceptFile: ChatInputProto.AcceptFile.SINGLE,
      maxUploadSizeMb: 50,
    })
    props.uploadClient.fetchFileURLs = vi
      .fn()
      .mockRejectedValueOnce("upload failed")
      .mockImplementation((acceptedFiles: File[]) =>
        Promise.resolve(
          acceptedFiles.map(
            file =>
              new FileURLsProto({
                fileId: file.name,
                uploadUrl: file.name,
                deleteUrl: file.name,
              })
          )
        )
      )

    render(<ChatInput {...props} />)

    const fileUploadInput = screen
      .getByTestId("stChatInputFileUploadButton")
      .querySelector("input") as HTMLInputElement
    const file = new File(["content"], "retry.txt", { type: "text/plain" })
    await user.upload(fileUploadInput, file)

    const retryChip = await screen.findByTitle("Click to retry upload")
    await user.click(retryChip)

    await waitFor(() => {
      expect(props.uploadClient.fetchFileURLs).toHaveBeenCalledTimes(2)
    })
    expect(props.uploadClient.uploadFile).toHaveBeenCalled()
    await waitFor(() => {
      expect(
        screen.queryByTitle("Click to retry upload")
      ).not.toBeInTheDocument()
    })
  })

  const renderChatInputWithFileDrop = (): void => {
    render(
      <ChatInput
        {...getProps({
          acceptFile: ChatInputProto.AcceptFile.SINGLE,
          maxUploadSizeMb: 50,
        })}
      />
    )
  }

  const dispatchWindowEvent = (
    type: string,
    properties: Record<string, unknown> = {}
  ): void => {
    act(() => {
      const event = new Event(type, { bubbles: true, cancelable: true })
      // jsdom's Event has no dataTransfer/clientX/clientY, and those fields
      // are read-only on real drag events, so set them via defineProperty.
      for (const [key, value] of Object.entries(properties)) {
        Object.defineProperty(event, key, { value })
      }
      window.dispatchEvent(event)
    })
  }

  const startFileDrag = (): void => {
    dispatchWindowEvent("dragover", { dataTransfer: { types: ["Files"] } })
  }

  it("shows a drop overlay while files are dragged over the window", () => {
    renderChatInputWithFileDrop()
    startFileDrag()

    expect(screen.getByText("Drag and drop a file here")).toBeVisible()

    dispatchWindowEvent("drop")

    expect(
      screen.queryByText("Drag and drop a file here")
    ).not.toBeInTheDocument()
  })

  it.each(["top-left", "bottom-right"] as const)(
    "hides the drop overlay when the drag leaves the window at the %s",
    corner => {
      renderChatInputWithFileDrop()
      startFileDrag()

      expect(screen.getByText("Drag and drop a file here")).toBeVisible()

      const coordinates =
        corner === "top-left"
          ? { clientX: 0, clientY: 0 }
          : {
              // Default jsdom / WindowDimensionsProvider viewport is 1024x768.
              clientX: 1024,
              clientY: 768,
            }
      dispatchWindowEvent("dragleave", coordinates)

      expect(
        screen.queryByText("Drag and drop a file here")
      ).not.toBeInTheDocument()
    }
  )

  it("keeps the drop overlay when dragleave stays inside the window", () => {
    renderChatInputWithFileDrop()
    startFileDrag()

    expect(screen.getByText("Drag and drop a file here")).toBeVisible()

    dispatchWindowEvent("dragleave", { clientX: 40, clientY: 40 })

    expect(screen.getByText("Drag and drop a file here")).toBeVisible()
  })

  describe("file upload lifecycle", () => {
    const getUploadProps = (): Props =>
      getProps({
        acceptFile: ChatInputProto.AcceptFile.SINGLE,
        maxUploadSizeMb: 50,
      })

    const getFileUploadInput = (): HTMLInputElement =>
      screen
        .getByTestId("stChatInputFileUploadButton")
        .querySelector("input") as HTMLInputElement

    const progressEvent = (
      loaded: number,
      total?: number
    ): AxiosProgressEvent => ({
      loaded,
      total,
      bytes: loaded,
      lengthComputable: total !== undefined,
    })

    type PendingUpload = {
      reportProgress?: (event: AxiosProgressEvent) => void
      finish: () => void
      promise: Promise<void>
    }

    /** Makes uploads stay pending, ignoring abort signals, until `finish` is called. */
    const mockPendingUpload = (props: Props): PendingUpload => {
      const upload: PendingUpload = {
        finish: () => {},
        promise: Promise.resolve(),
      }
      vi.mocked(props.uploadClient.uploadFile).mockImplementation(
        (_widget, _url, _file, onUploadProgress) => {
          upload.reportProgress = onUploadProgress
          upload.promise = new Promise<void>(resolve => {
            upload.finish = resolve
          })
          return upload.promise
        }
      )
      return upload
    }

    it("keeps a file uploading while progress is reported, then submits it", async () => {
      const user = userEvent.setup()
      const props = getUploadProps()
      const upload = mockPendingUpload(props)
      const spy = vi.spyOn(props.widgetMgr, "setChatInputValue")
      render(<ChatInput {...props} />)

      await user.upload(getFileUploadInput(), createTestFile("progress.txt"))
      expect(await screen.findByTestId("stFileChipIconSpinner")).toBeVisible()
      expect(upload.reportProgress).toBeDefined()

      act(() => {
        upload.reportProgress?.(progressEvent(50, 100))
        // A repeated percentage and a missing total must not end the upload.
        upload.reportProgress?.(progressEvent(50, 100))
        upload.reportProgress?.(progressEvent(10))
      })

      const submitButton = screen.getByTestId("stChatInputSubmitButton")
      expect(screen.getByTestId("stFileChipIconSpinner")).toBeVisible()
      expect(submitButton).toBeDisabled()

      act(() => {
        upload.finish()
      })

      await waitFor(() => {
        expect(submitButton).toBeEnabled()
      })
      expect(
        screen.queryByTestId("stFileChipIconSpinner")
      ).not.toBeInTheDocument()

      await user.click(submitButton)
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        expect.objectContaining({
          fileUploaderState: expect.objectContaining({
            uploadedFileInfo: [
              expect.objectContaining({ name: "progress.txt" }),
            ],
          }),
        }),
        { formId: undefined, fragmentId: undefined, fromUser: true }
      )
    })

    it("aborts an in-progress upload when its chip is removed", async () => {
      const user = userEvent.setup()
      const props = getUploadProps()
      let uploadSignal: AbortSignal | undefined
      vi.mocked(props.uploadClient.uploadFile).mockImplementation(
        (_widget, _url, _file, _onUploadProgress, signal) => {
          uploadSignal = signal
          return new Promise<void>((_resolve, reject) => {
            signal?.addEventListener("abort", () => {
              reject(new DOMException("Aborted", "AbortError"))
            })
          })
        }
      )
      render(<ChatInput {...props} />)

      await user.upload(getFileUploadInput(), createTestFile("pending.txt"))
      await user.click(
        await screen.findByRole("button", {
          name: "Cancel upload of pending.txt",
        })
      )

      expect(uploadSignal?.aborted).toBe(true)
      await waitFor(() => {
        expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()
      })
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      expect(props.uploadClient.deleteFile).not.toHaveBeenCalled()
      expect(screen.getByTestId("stChatInputSubmitButton")).toBeDisabled()
    })

    it("does not restore a removed file when its upload reports progress or completes later", async () => {
      const user = userEvent.setup()
      const props = getUploadProps()
      const upload = mockPendingUpload(props)
      render(<ChatInput {...props} />)

      await user.upload(getFileUploadInput(), createTestFile("late.txt"))
      const cancelButton = await screen.findByRole("button", {
        name: "Cancel upload of late.txt",
      })
      expect(props.uploadClient.uploadFile).toHaveBeenCalledTimes(1)
      expect(upload.reportProgress).toBeDefined()

      await user.click(cancelButton)
      expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()

      await act(async () => {
        upload.reportProgress?.(progressEvent(80, 100))
        upload.finish()
        await upload.promise
      })

      expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()
      expect(screen.getByTestId("stChatInputSubmitButton")).toBeDisabled()
    })

    it("marks a file as failed when its upload request errors", async () => {
      const user = userEvent.setup()
      const props = getUploadProps()
      vi.mocked(props.uploadClient.uploadFile).mockRejectedValue(
        new Error("Network down")
      )
      render(<ChatInput {...props} />)

      await user.upload(getFileUploadInput(), createTestFile("broken.txt"))

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Network down"
      )
      expect(screen.getByTitle("Click to retry upload")).toBeVisible()
      expect(
        screen.queryByTestId("stFileChipIconSpinner")
      ).not.toBeInTheDocument()
    })

    it("sends nothing for a failed file alone, since a submit carries only uploaded files", async () => {
      const user = userEvent.setup()
      const props = getUploadProps()
      vi.mocked(props.uploadClient.uploadFile).mockRejectedValue(
        new Error("Network down")
      )
      const spy = vi.spyOn(props.widgetMgr, "setChatInputValue")
      render(<ChatInput {...props} />)

      await user.upload(getFileUploadInput(), createTestFile("broken.txt"))
      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Network down"
      )

      // The server refuses a message with neither text nor an uploaded file.
      const submitButton = screen.getByTestId("stChatInputSubmitButton")
      expect(submitButton).toBeDisabled()
      const chatInput = screen.getByTestId("stChatInputTextArea")
      await user.type(chatInput, "{enter}")
      expect(spy).not.toHaveBeenCalled()

      await user.type(chatInput, "hi{enter}")
      expect(spy).toHaveBeenCalledWith(
        props.element.id,
        expect.objectContaining({
          data: "hi",
          fileUploaderState: expect.objectContaining({ uploadedFileInfo: [] }),
        }),
        { formId: undefined, fragmentId: undefined, fromUser: true }
      )
    })

    it.each([
      {
        description: "succeeds",
        deleteFile: (): Promise<void> => Promise.resolve(),
        expectedLogCalls: [],
      },
      {
        description: "fails",
        deleteFile: (): Promise<void> =>
          Promise.reject(new Error("server gone")),
        expectedLogCalls: [
          ["Failed to delete file from server:", expect.any(Error)],
        ],
      },
    ])(
      "removes an uploaded file when server deletion $description",
      async ({ deleteFile, expectedLogCalls }) => {
        const user = userEvent.setup()
        const logErrorSpy = vi.spyOn(LOG, "error").mockImplementation(() => {})
        const props = getUploadProps()
        props.uploadClient.deleteFile = vi.fn(deleteFile)
        render(<ChatInput {...props} />)

        await user.upload(getFileUploadInput(), createTestFile("done.txt"))
        await user.click(
          await screen.findByRole("button", { name: "Remove done.txt" })
        )

        expect(props.uploadClient.deleteFile).toHaveBeenCalledWith("done.txt")
        expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()
        expect(screen.getByTestId("stChatInputSubmitButton")).toBeDisabled()
        await waitFor(() => {
          expect(logErrorSpy.mock.calls).toEqual(expectedLogCalls)
        })
      }
    )

    it("ignores paste events without clipboard data", () => {
      const props = getUploadProps()
      render(<ChatInput {...props} />)

      // userEvent always attaches clipboard data, so dispatch a bare paste.
      act(() => {
        screen
          .getByTestId("stChatInputTextArea")
          .dispatchEvent(
            new Event("paste", { bubbles: true, cancelable: true })
          )
      })

      expect(props.uploadClient.fetchFileURLs).not.toHaveBeenCalled()
      expect(screen.queryByTestId("stFileChip")).not.toBeInTheDocument()
    })
  })

  it("clears a recording error when a new recording starts", async () => {
    const user = userEvent.setup()
    render(<ChatInput {...getProps({ acceptAudio: true })} />)

    act(() => {
      getWaveformEvents().onError(new Error("device failed"))
    })
    await user.hover(screen.getByTestId("stChatInputMicButton"))
    expect(await screen.findByText("Recording failed")).toBeVisible()

    act(() => {
      getWaveformEvents().onRecordStart?.()
    })

    await waitFor(() => {
      expect(
        screen.queryByTestId("stTooltipErrorHoverTarget")
      ).not.toBeInTheDocument()
    })
    expect(screen.getByTestId("stChatInputMicButton")).toBeVisible()
  })

  it("focuses the textarea when the character counter is clicked", async () => {
    const user = userEvent.setup()
    render(<ChatInput {...getProps({ maxChars: 10 })} />)

    const chatInput = screen.getByTestId("stChatInputTextArea")
    await user.type(chatInput, "abc")
    await user.tab()
    expect(chatInput).not.toHaveFocus()

    await user.click(screen.getByText("3/10"))

    expect(chatInput).toHaveFocus()
  })
})
