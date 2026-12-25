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
  type ChangeEvent,
  type ClipboardEvent,
  type KeyboardEvent,
  memo,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"

import { MicNone } from "@emotion-icons/material-outlined"
import {
  ArrowUpward,
  Check,
  Close,
  ErrorOutline,
  Stop,
} from "@emotion-icons/material-rounded"
import type { AxiosProgressEvent } from "axios"
import { useDropzone } from "react-dropzone"

import { useWindowDimensionsContext } from "@streamlit/lib"
import {
  ChatInput as ChatInputProto,
  type ChatInputValue,
  FileUploaderState as FileUploaderStateProto,
  type FileURLs,
  type streamlit,
  UploadedFileInfo as UploadedFileInfoProto,
} from "@streamlit/protobuf"
import { isNullOrEmptyString } from "@streamlit/utils"

import { RecordingCancelledError } from "~lib/components/audio/core/RecordingCancelledError"
import type { StopResult } from "~lib/components/audio/core/types"
import { useWaveformController } from "~lib/components/audio/core/useWaveformController"
import { LOG } from "~lib/components/ChatInput/logger"
import { ScriptRunContext } from "~lib/components/core/ScriptRunContext"
import { DynamicIcon } from "~lib/components/shared/Icon/DynamicIcon"
import Icon from "~lib/components/shared/Icon/Icon"
import InputInstructions from "~lib/components/shared/InputInstructions/InputInstructions"
import {
  InputSizeContext,
  useInputSize,
} from "~lib/components/shared/InputSize/inputSize"
import Tooltip, { Placement } from "~lib/components/shared/Tooltip/Tooltip"
import UploadedFileChips from "~lib/components/shared/UploadedFile/UploadedFileChips"
import type {
  UploadedStatus,
  UploadFileInfo,
} from "~lib/components/shared/UploadedFile/UploadFileInfo"
import { getAccept } from "~lib/components/widgets/FileUploader/utils"
import type { FileUploadClient } from "~lib/FileUploadClient"
import { useCalculatedDimensions } from "~lib/hooks/useCalculatedDimensions"
import { useEmotionTheme } from "~lib/hooks/useEmotionTheme"
import { useTextInputAutoExpand } from "~lib/hooks/useTextInputAutoExpand"
import useWidgetManagerElementState from "~lib/hooks/useWidgetManagerElementState"
import { ScriptRunState } from "~lib/ScriptRunState"
import { convertRemToPx } from "~lib/theme/utils"
import { FileSize, sizeConverter } from "~lib/util/FileHelper"
import { isEnterKeyPressed } from "~lib/util/inputUtils"
import {
  AcceptFileValue,
  chatInputAcceptFileProtoValueToEnum,
  isNullOrUndefined,
} from "~lib/util/utils"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

import ChatFileUploadButton from "./fileUpload/ChatFileUploadButton"
import ChatFileUploadDropzone from "./fileUpload/ChatFileUploadDropzone"
import { createDropHandler } from "./fileUpload/createDropHandler"
import { createUploadFileHandler } from "./fileUpload/createFileUploadHandler"
import { getPastedFiles } from "./fileUpload/fileUploadUtils"
import {
  StyledChatAudioWave,
  StyledChatInput,
  StyledChatInputContainer,
  StyledChatInputTextArea,
  StyledFilesArea,
  StyledInputInstructions,
  StyledInputRow,
  StyledLeftCluster,
  StyledRightCluster,
  StyledSendIconButton,
  StyledTextareaWrapper,
  StyledToolbarRow,
  StyledWaveformContainer,
} from "./styled-components"

/**
 * Identifies the script run that a submission triggered, so the widget can tell
 * when *that* run finishes and re-enable itself.
 *
 * Set when the user submits in "disable"/"stop" mode and cleared once the
 * matching run completes. While it's set, the widget is in "running mode" (input
 * disabled, stop button shown); `undefined` means no submission is in flight.
 *
 * The fields pin down which completion counts as "our run" versus an unrelated
 * run that happened to be in flight at submit time (see field docs below).
 */
type SubmittedRunScope = {
  /** The fragment that owns the chat input, or null for a page-level widget. */
  fragmentId: string | null
  /**
   * scriptRunId active when the user submitted. The run we trigger gets a fresh
   * id once it starts, so comparing against this id lets us skip an unrelated run
   * that was already in flight at submit time and avoid re-enabling too early.
   */
  scriptRunIdAtSubmit: string
  /**
   * scriptRunFinishedSequence at submit time. We react only to completions the
   * frontend reports after this baseline.
   */
  scriptRunFinishedSequence: number
}

export interface Props {
  disabled: boolean
  element: ChatInputProto
  widgetMgr: WidgetStateManager
  uploadClient: FileUploadClient
  fragmentId?: string
  heightConfig?: streamlit.HeightConfig.$Properties | null
}

const updateFile = (
  id: number,
  fileInfo: UploadFileInfo,
  currentFiles: UploadFileInfo[]
): UploadFileInfo[] => currentFiles.map(f => (f.id === id ? fileInfo : f))

const getFile = (
  localFileId: number,
  currentFiles: UploadFileInfo[]
): UploadFileInfo | undefined => currentFiles.find(f => f.id === localFileId)

function ChatInput({
  disabled,
  element,
  widgetMgr,
  fragmentId,
  uploadClient,
  heightConfig,
}: Props): React.ReactElement {
  const theme = useEmotionTheme()
  const inputSize = useInputSize(element.size)

  const { placeholder, maxChars } = element

  const counterRef = useRef(0)
  const chatInputRef = useRef<HTMLTextAreaElement>(null)
  const processedSetValueRef = useRef(false)
  const waveformContainerRef = useRef<HTMLDivElement>(null)
  const uploadAbortControllerRef = useRef<AbortController | null>(null)

  const { width, elementRef } = useCalculatedDimensions()
  const { innerWidth, innerHeight } = useWindowDimensionsContext()

  // The value specified by the user via the UI. If the user didn't touch this widget's UI, the default value is used.
  const [value, setValue] = useState(element.default)
  const [files, setFiles] = useState<UploadFileInfo[]>([])
  const [fileDragged, setFileDragged] = useState(false)
  const [audioUploading, setAudioUploading] = useState(false)
  const [recordingError, setRecordingError] = useState<string | null>(null)
  /** Whether the controller reported an error during the current mic attempt. */
  const recordingErrorReportedRef = useRef(false)
  const [isStacked, setIsStacked] = useState(false)

  // Forces dropzone to remount when files are cleared
  const [dropzoneResetCounter, setDropzoneResetCounter] = useState(0)

  const acceptAudio = element.acceptAudio

  const {
    scriptRunFinishedFragmentIds,
    scriptRunFinishedSequence,
    scriptRunId,
    scriptRunState,
    stopScript,
  } = useContext(ScriptRunContext)
  // Tracks the run our last submission triggered; undefined when idle. Drives
  // running mode and re-enable timing (see SubmittedRunScope).
  const [submittedRunScope, setSubmittedRunScope] =
    useWidgetManagerElementState<SubmittedRunScope | undefined>({
      widgetMgr,
      id: element.id,
      key: "submittedRunScope",
      defaultValue: undefined,
    })
  const submitMode = element.submitMode

  // Cleanup: abort any in-progress uploads on unmount
  useEffect(() => {
    return () => {
      if (uploadAbortControllerRef.current) {
        uploadAbortControllerRef.current.abort()
      }
    }
  }, [])

  // Track if we've done the initial height calculation with a valid width.
  // This prevents unnecessary recalculations on every window resize.
  const hasInitializedWithWidthRef = useRef(false)

  const autoExpand = useTextInputAutoExpand({
    textareaRef: chatInputRef,
    dependencies: [placeholder, isStacked],
  })
  const { updateScrollHeight } = autoExpand

  // Recalculate height once when width first becomes available (ResizeObserver is async).
  useLayoutEffect(() => {
    if (width > 0 && !hasInitializedWithWidthRef.current) {
      hasInitializedWithWidthRef.current = true
      updateScrollHeight()
    }
  }, [width, updateScrollHeight])

  // Cache font string and available width for text measurement
  // These values only change on mount or resize, not on every keystroke
  const fontStringRef = useRef<string>("")
  const availableWidthRef = useRef<number>(0)

  // Reusable canvas for text measurement - avoids creating new canvas on every keystroke
  const measureCanvasRef = useRef<HTMLCanvasElement | null>(null)
  const measureCtxRef = useRef<CanvasRenderingContext2D | null>(null)

  // Helper to measure textarea dimensions and cache font/width values
  const updateMeasurements = useCallback(
    (textarea: HTMLTextAreaElement): void => {
      const computedStyle = getComputedStyle(textarea)
      fontStringRef.current = `${computedStyle.fontWeight} ${computedStyle.fontSize} ${computedStyle.fontFamily}`

      const paddingLeft = Number.parseFloat(computedStyle.paddingLeft) || 0
      const paddingRight = Number.parseFloat(computedStyle.paddingRight) || 0
      availableWidthRef.current =
        // eslint-disable-next-line streamlit-custom/no-force-reflow-access -- Safe: runs inside ResizeObserver callback or useLayoutEffect after paint
        textarea.clientWidth - paddingLeft - paddingRight
    },
    []
  )

  // Measure textarea when it becomes visible (e.g., after recording ends)
  // useLayoutEffect runs synchronously after DOM mutations, guaranteeing the ref exists
  // This is more reliable than setTimeout which has no timing guarantees
  useLayoutEffect(() => {
    const textarea = chatInputRef.current
    if (!textarea) {
      return
    }

    // Measure immediately
    updateMeasurements(textarea)

    // Set up ResizeObserver for future resizes
    const observer = new ResizeObserver(() => updateMeasurements(textarea))
    observer.observe(textarea)

    return () => observer.disconnect()
  }, [updateMeasurements, isStacked])

  // Manage stacked layout mode transitions
  // Switch to stacked when text fills the available width
  useEffect(() => {
    if (value === "") {
      setIsStacked(false)
      return
    }

    if (isStacked) {
      return
    }

    const textarea = chatInputRef.current
    if (!textarea) {
      return
    }

    // If measurements aren't cached yet, compute them now
    if (availableWidthRef.current <= 0 || !fontStringRef.current) {
      updateMeasurements(textarea)
    }

    // Still no measurements? Can't determine layout
    if (availableWidthRef.current <= 0 || !fontStringRef.current) {
      return
    }

    // Canvas measureText is cheap - doesn't force reflow
    // Reuse canvas element to avoid GC churn on every keystroke
    if (!measureCanvasRef.current) {
      measureCanvasRef.current = document.createElement("canvas")
      measureCtxRef.current = measureCanvasRef.current.getContext("2d")
    }
    const ctx = measureCtxRef.current
    if (ctx) {
      ctx.font = fontStringRef.current
      const textWidth = ctx.measureText(value).width

      // Switch to stacked when text width approaches available width
      // Use a small buffer (10px) to trigger before text actually touches the edge
      if (textWidth > availableWidthRef.current - 10) {
        setIsStacked(true)
      }
    }
  }, [value, isStacked, updateMeasurements])

  /**
   * @returns True if the user-specified state.value has not yet been synced to
   * the WidgetStateManager.
   */
  const dirty = useMemo(() => {
    if (files.some(f => f.status.type === "uploading")) {
      return false
    }

    return value !== "" || files.length > 0
  }, [files, value])

  const acceptFile = chatInputAcceptFileProtoValueToEnum(element.acceptFile)
  const maxFileSize = sizeConverter(
    element.maxUploadSizeMb,
    FileSize.Megabyte,
    FileSize.Byte
  )

  const addFiles = useCallback(
    // eslint-disable-next-line react-hooks/preserve-manual-memoization -- setFiles is a stable setter
    (filesToAdd: UploadFileInfo[]): void =>
      setFiles(currentFiles => [...currentFiles, ...filesToAdd]),
    []
  )

  const deleteUploadedFile = useCallback(
    (file: UploadFileInfo): void => {
      // Abort ongoing upload if file is still uploading
      if (file.status.type === "uploading") {
        file.status.abortController.abort()
      }

      // Delete file from server if it was successfully uploaded
      if (
        file.status.type === "uploaded" &&
        !isNullOrEmptyString(file.status.fileUrls.deleteUrl)
      ) {
        // Fire-and-forget deletion - errors are not critical to user flow
        uploadClient
          .deleteFile(file.status.fileUrls.deleteUrl)
          .catch((error: unknown) => {
            // Log deletion errors for observability, but don't block the user
            // File may already be deleted or server unavailable
            LOG.error("Failed to delete file from server:", error)
          })
      }
    },
    [uploadClient]
  )

  const deleteFile = useCallback(
    // eslint-disable-next-line react-hooks/preserve-manual-memoization -- setFiles and setDropzoneResetCounter are stable setters
    (fileId: number): void => {
      setFiles(prevFiles => {
        const file = getFile(fileId, prevFiles)
        if (isNullOrUndefined(file)) {
          return prevFiles
        }

        deleteUploadedFile(file)

        const newFiles = prevFiles.filter(fileArg => fileArg.id !== fileId)

        // Reset dropzone when all files are cleared
        if (newFiles.length === 0) {
          setDropzoneResetCounter(c => c + 1)
        }

        return newFiles
      })
    },
    [deleteUploadedFile]
  )

  // Reference to dropHandler for retry functionality
  // This is set after dropHandler is created below
  const dropHandlerRef = useRef<
    ((acceptedFiles: File[], rejectedFiles: never[]) => void) | null
  >(null)

  const submittedRunMatchesFragmentIds = useCallback(
    (fragmentIds: Array<string>): boolean => {
      if (submittedRunScope === undefined) {
        return false
      }

      return submittedRunScope.fragmentId === null
        ? fragmentIds.length === 0
        : fragmentIds.includes(submittedRunScope.fragmentId)
    },
    [submittedRunScope]
  )

  // Stop tracking the submission once the run this chat input triggered
  // finishes. We act on a scriptFinished only when it:
  //   1. arrives after the submission (sequence guard), and
  //   2. comes from a run that started after the submission. The run we trigger
  //      gets a new scriptRunId when it starts, so ignoring the id that was
  //      active at submit time keeps us from re-enabling the widget when an
  //      unrelated run that was already in flight finishes.
  // We then re-enable when the completion matches our run: the same fragment, or
  // any full-script run (which supersedes pending fragment work and also covers
  // st.rerun(), stops, and compile errors that report no fragment ids).
  useEffect(() => {
    if (
      submittedRunScope === undefined ||
      scriptRunFinishedSequence <=
        submittedRunScope.scriptRunFinishedSequence ||
      scriptRunId === submittedRunScope.scriptRunIdAtSubmit
    ) {
      return
    }

    if (
      submittedRunMatchesFragmentIds(scriptRunFinishedFragmentIds) ||
      scriptRunFinishedFragmentIds.length === 0
    ) {
      setSubmittedRunScope(undefined)
    }
  }, [
    scriptRunFinishedFragmentIds,
    scriptRunFinishedSequence,
    scriptRunId,
    submittedRunMatchesFragmentIds,
    submittedRunScope,
    setSubmittedRunScope,
  ])

  // submit_mode state: determine if widget is in running mode and which button to show.
  // In "disable" and "stop" modes, the widget enters running mode the moment the
  // user submits (submittedRunScope is set) and stays there until the run it
  // triggered completes. We intentionally do not wait for scriptRunState to flip
  // to RUNNING/RERUN_REQUESTED: widget submissions send the rerun request
  // directly without first moving the app into RERUN_REQUESTED, which would
  // otherwise leave a window where the input stays enabled (and shows no stop
  // button) until the server reports the run.
  const stopRequested = scriptRunState === ScriptRunState.STOP_REQUESTED
  const isInRunningMode =
    !disabled &&
    submittedRunScope !== undefined &&
    submitMode !== ChatInputProto.SubmitMode.SUBMIT_MODE_SUBMIT
  // Once the user has requested a stop, the stop button has done its job: revert
  // to the (disabled) send button so the click is acknowledged immediately,
  // even if the script keeps running until a blocking call returns.
  const showStopButton =
    isInRunningMode &&
    submitMode === ChatInputProto.SubmitMode.SUBMIT_MODE_STOP &&
    !stopRequested
  // Alias for the disabling call sites below; same condition as isInRunningMode.
  const isDisabledDuringRun = isInRunningMode

  // Disabling the textarea makes the browser drop focus from it. When the run
  // finishes and the widget re-enables, restore focus so the user can keep
  // typing the next message ("focus is preserved" in the spec). We only do this
  // for the run-driven disable transition, not when the widget is explicitly
  // disabled via the `disabled` prop.
  //
  // `disabled` is in the dependency array, so this effect also runs when only
  // `disabled` changes (without `isDisabledDuringRun` changing). The
  // `wasDisabledDuringRunRef` guard is essential here: it ensures we only
  // refocus on the run-driven disable -> enable transition and never on
  // unrelated `disabled` prop changes.
  const wasDisabledDuringRunRef = useRef(false)
  useEffect(() => {
    if (wasDisabledDuringRunRef.current && !isDisabledDuringRun && !disabled) {
      chatInputRef.current?.focus()
    }
    wasDisabledDuringRunRef.current = isDisabledDuringRun
  }, [isDisabledDuringRun, disabled])

  // A stop click can land during the submit-before-RUNNING window described
  // above, where `stopScript` is still a no-op. Remember the intent and flush
  // it once the run starts (effect below).
  const pendingStopRef = useRef(false)
  const handleStopClick = useCallback((): void => {
    if (
      scriptRunState === ScriptRunState.RUNNING ||
      scriptRunState === ScriptRunState.RERUN_REQUESTED
    ) {
      // The run is already active, so stop it immediately.
      stopScript()
      return
    }
    // The triggered run has not started yet; defer the stop until it does.
    pendingStopRef.current = true
  }, [scriptRunState, stopScript])

  // Flush a deferred stop request once the run the user wanted to stop starts.
  useEffect(() => {
    if (
      pendingStopRef.current &&
      (scriptRunState === ScriptRunState.RUNNING ||
        scriptRunState === ScriptRunState.RERUN_REQUESTED)
    ) {
      pendingStopRef.current = false
      stopScript()
    }
  }, [scriptRunState, stopScript])

  // eslint-disable-next-line react-hooks/preserve-manual-memoization -- dropHandlerRef is a ref, setFiles is a stable setter
  const handleRetry = useCallback((fileInfo: UploadFileInfo): void => {
    if (!fileInfo.file || fileInfo.status.type !== "error") {
      return
    }

    // Remove the failed file from state
    setFiles(prevFiles => prevFiles.filter(f => f.id !== fileInfo.id))

    // Re-trigger the upload using the drop handler
    if (dropHandlerRef.current) {
      dropHandlerRef.current([fileInfo.file], [])
    }
  }, [])

  const createChatInputWidgetFilesValue =
    useCallback((): FileUploaderStateProto => {
      const uploadedFileInfo: UploadedFileInfoProto[] = files
        .filter(f => f.status.type === "uploaded")
        .map(f => {
          const { name, size, status } = f
          const { fileId, fileUrls } = status as UploadedStatus
          return new UploadedFileInfoProto({
            fileId,
            fileUrls,
            name,
            size,
          })
        })

      return new FileUploaderStateProto({ uploadedFileInfo })
    }, [files])

  const getNextLocalFileId = (): number => {
    return counterRef.current++
  }

  const dropHandler = createDropHandler({
    acceptMultipleFiles:
      acceptFile === AcceptFileValue.Multiple ||
      acceptFile === AcceptFileValue.Directory,
    maxFileSize: maxFileSize,
    uploadClient: uploadClient,
    uploadFile: createUploadFileHandler({
      getNextLocalFileId,
      addFiles,
      updateFile: (id: number, fileInfo: UploadFileInfo) => {
        setFiles(prevFiles => updateFile(id, fileInfo, prevFiles))
      },
      uploadClient,
      element: { id: element.id, formId: "" },
      onUploadProgress: (e: AxiosProgressEvent, fileId: number) => {
        setFiles(prevFiles => {
          const file = getFile(fileId, prevFiles)
          if (isNullOrUndefined(file) || file.status.type !== "uploading") {
            return prevFiles
          }

          const newProgress = e.total
            ? Math.round((e.loaded * 100) / e.total)
            : 0
          if (file.status.progress === newProgress) {
            return prevFiles
          }

          return updateFile(
            fileId,
            file.setStatus({
              type: "uploading",
              abortController: file.status.abortController,
              progress: newProgress,
            }),
            prevFiles
          )
        })
      },
      onUploadComplete: (id: number, fileUrls: FileURLs.$Properties) => {
        setFiles(prevFiles => {
          const curFile = getFile(id, prevFiles)
          if (
            isNullOrUndefined(curFile) ||
            curFile.status.type !== "uploading"
          ) {
            // The file may have been canceled right before the upload
            // completed. In this case, we just bail.
            return prevFiles
          }

          return updateFile(
            curFile.id,
            curFile.setStatus({
              type: "uploaded",
              fileId: fileUrls.fileId as string,
              fileUrls,
            }),
            prevFiles
          )
        })
      },
    }),
    addFiles,
    getNextLocalFileId,
    deleteExistingFiles: () => files.forEach(f => deleteFile(f.id)),
    onUploadComplete: () => {
      if (chatInputRef.current) {
        chatInputRef.current.focus()
      }
    },
    element,
  })

  // Store dropHandler in ref for retry functionality
  dropHandlerRef.current = dropHandler

  const handlePaste = useCallback(
    (e: ClipboardEvent<HTMLTextAreaElement>): void => {
      if (
        disabled ||
        isDisabledDuringRun ||
        acceptFile === AcceptFileValue.None
      ) {
        return
      }

      // The browser leaves paste data null when a paste has none. React types
      // `clipboardData` as always present, so read the native event.
      const clipboardData = e.nativeEvent.clipboardData
      if (!clipboardData) {
        return
      }

      const pastedFiles = getPastedFiles(clipboardData)
      if (pastedFiles.length === 0) {
        return
      }

      e.preventDefault()
      dropHandlerRef.current?.(pastedFiles, [])
    },
    [acceptFile, disabled, isDisabledDuringRun]
  )

  const { getRootProps, getInputProps } = useDropzone({
    onDrop: dropHandler,
    multiple:
      acceptFile === AcceptFileValue.Multiple ||
      acceptFile === AcceptFileValue.Directory,
    accept: getAccept(element.fileType),
    maxSize: maxFileSize,
    disabled: disabled || isDisabledDuringRun,
    // Disable the File System Access API to avoid browser-specific issues
    // with drag-and-drop uploads (see issue #6176 and FileDropzone usage).
    useFsAccessApi: false,
  })

  const submitChatInput = useCallback(
    // eslint-disable-next-line react-hooks/preserve-manual-memoization -- chatInputRef is a ref; setFiles/setValue/setIsStacked/setDropzoneResetCounter are stable setters
    (audioInfo?: UploadedFileInfoProto): void => {
      // We want the chat input to always be in focus
      // even if the user clicks the submit button
      if (chatInputRef.current) {
        chatInputRef.current.focus()
      }

      // Allow submission if:
      // - dirty=true (user typed text or uploaded files), OR
      // - audioInfo is provided (audio was just recorded and uploaded)
      // Audio bypasses the dirty check because it's uploaded and submitted
      // immediately without being added to the files state.
      if ((!dirty && !audioInfo) || disabled || isDisabledDuringRun) {
        return
      }

      const filesValue = createChatInputWidgetFilesValue()

      const composedValue: ChatInputValue.$Properties = {
        data: value,
        fileUploaderState: filesValue,
        audioFileInfo: audioInfo,
      }

      widgetMgr.setChatInputValue(element.id, composedValue, {
        // Chat input cannot be placed inside a form.
        formId: undefined,
        fragmentId,
        fromUser: true,
      })

      // Track submission for submit_mode behavior
      if (submitMode !== ChatInputProto.SubmitMode.SUBMIT_MODE_SUBMIT) {
        // A new submission starts a fresh run scope, so drop any stop intent
        // left over from a previous (never-started) run.
        pendingStopRef.current = false
        // `fragmentId` is an empty string for top-level (non-fragment) widgets
        // because it comes from a protobuf string field. Normalize empty values
        // to null so the run-scope matcher treats them as full-script runs.
        setSubmittedRunScope({
          fragmentId: isNullOrEmptyString(fragmentId) ? null : fragmentId,
          scriptRunIdAtSubmit: scriptRunId,
          scriptRunFinishedSequence,
        })
      }

      // Reset dropzone when files are cleared on submit
      if (files.length > 0) {
        setDropzoneResetCounter(c => c + 1)
      }

      setFiles([])
      setValue("")
      setIsStacked(false)
      autoExpand.clearScrollHeight()
    },
    [
      dirty,
      disabled,
      isDisabledDuringRun,
      value,
      files.length,
      createChatInputWidgetFilesValue,
      widgetMgr,
      element,
      fragmentId,
      autoExpand,
      submitMode,
      scriptRunId,
      scriptRunFinishedSequence,
      setSubmittedRunScope,
    ]
  )

  // Handle audio approval and upload
  const handleAudioApprove = useCallback(
    // eslint-disable-next-line react-hooks/preserve-manual-memoization -- chatInputRef and uploadAbortControllerRef are refs; setAudioUploading and setRecordingError are stable setters
    async (wav: Blob): Promise<void> => {
      // Convert blob to File
      const timestamp = new Date().toISOString().replaceAll(/[:.]/g, "-")
      const audioFile = new File([wav], `audio-${timestamp}.wav`, {
        type: "audio/wav",
      })

      try {
        setAudioUploading(true)

        // 1. Fetch upload URL
        const fileURLsArray = await uploadClient.fetchFileURLs([audioFile])

        if (fileURLsArray.length === 0) {
          throw new Error("Failed to get upload URL for audio file")
        }

        const fileUrls = fileURLsArray[0]

        // 2. Upload audio file with progress tracking
        uploadAbortControllerRef.current = new AbortController()
        await uploadClient.uploadFile(
          { id: element.id, formId: "" },
          fileUrls.uploadUrl as string,
          audioFile,
          () => {
            // Progress callback - track upload progress (could display percentage if needed)
          },
          uploadAbortControllerRef.current.signal
        )

        // 3. Create audio file info
        const audioInfo = new UploadedFileInfoProto({
          fileId: fileUrls.fileId as string,
          fileUrls,
          name: audioFile.name,
          size: audioFile.size,
        })

        // 4. Submit immediately with audio info
        submitChatInput(audioInfo)
      } catch (error) {
        const errorMessage = "Recording failed"
        LOG.error("Audio upload failed:", error)
        setRecordingError(errorMessage)
        // Refocus on input after error
        if (chatInputRef.current) {
          chatInputRef.current.focus()
        }
      } finally {
        setAudioUploading(false)
      }
    },
    [uploadClient, element, submitChatInput]
  )

  // Memoize events to ensure fresh closures when dependencies change
  const controllerEvents = useMemo(
    // eslint-disable-next-line react-hooks/preserve-manual-memoization -- setRecordingError is a stable setter
    () => ({
      onApprove: handleAudioApprove,
      onPermissionDenied: () => {
        const errorMessage = "Microphone access denied"
        recordingErrorReportedRef.current = true
        setRecordingError(errorMessage)
        LOG.error("Permission denied:", errorMessage)
      },
      onError: (error: Error) => {
        const errorMessage = "Recording failed"
        recordingErrorReportedRef.current = true
        setRecordingError(errorMessage)
        LOG.error("Recording error:", error)
      },
      onRecordStart: () => {
        setRecordingError(null)
      },
    }),
    [handleAudioApprove]
  )

  // Create waveform controller for audio recording
  const controller = useWaveformController({
    containerRef: waveformContainerRef,
    sampleRate: element.audioSampleRate ?? undefined,
    events: controllerEvents,
  })

  const handleSubmit = useCallback((): void => {
    submitChatInput()
  }, [submitChatInput])

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>): void => {
    const { metaKey, ctrlKey, shiftKey } = e
    const shouldSubmit =
      isEnterKeyPressed(e) && !shiftKey && !ctrlKey && !metaKey

    if (shouldSubmit) {
      e.preventDefault()

      handleSubmit()
    }
  }

  const handleChange = (e: ChangeEvent<HTMLTextAreaElement>): void => {
    const { value: targetValue } = e.target

    if (maxChars !== 0 && targetValue.length > maxChars) {
      return
    }

    setValue(targetValue)
    updateScrollHeight()

    // Clear recording error when user starts typing
    if (recordingError !== null) {
      setRecordingError(null)
    }
  }

  const handleMicClick = useCallback(
    // eslint-disable-next-line react-hooks/preserve-manual-memoization -- setRecordingError is a stable setter
    async (e: React.MouseEvent) => {
      e.preventDefault()
      e.stopPropagation()

      if (
        !acceptAudio ||
        disabled ||
        isDisabledDuringRun ||
        controller.state === "recording"
      ) {
        return
      }

      // An earlier attempt's error stays visible until this attempt resolves:
      // clearing it here would swap the mic button out of its error tooltip
      // and drop keyboard focus.
      recordingErrorReportedRef.current = false
      try {
        await controller.start()
      } catch (error) {
        LOG.error("Failed to start recording:", error)
        // The controller reports most failures (e.g. permission denied) via
        // its events before rejecting; keep that message and fall back to a
        // generic one only for failures it didn't report.
        // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition -- onPermissionDenied/onError set this ref while start() is awaited; TypeScript only sees the reset above
        if (!recordingErrorReportedRef.current) {
          setRecordingError("Recording failed")
        }
      }
    },
    [acceptAudio, disabled, isDisabledDuringRun, controller]
  )

  const handleRecordingCancel = useCallback(() => {
    controller.cancel()
    if (chatInputRef.current) {
      chatInputRef.current.focus()
    }
  }, [controller])

  const handleRecordingApprove = useCallback(async () => {
    let stopResult: StopResult
    try {
      stopResult = await controller.stop()
    } catch (error) {
      // Cancelling while the stop is pending is not a recording failure.
      if (error instanceof RecordingCancelledError) {
        return
      }
      throw error
    }
    await controller.approve(stopResult.blob)
  }, [controller])

  // Void wrappers for async handlers to satisfy eslint
  const handleMicClickVoid = useCallback(
    (e: React.MouseEvent) => {
      void handleMicClick(e)
    },
    [handleMicClick]
  )

  const handleRecordingApproveVoid = useCallback(() => {
    void handleRecordingApprove()
  }, [handleRecordingApprove])

  const focusInput = useCallback(() => {
    if (chatInputRef.current) {
      chatInputRef.current.focus()
    }
  }, [])

  // Handle setValue command from backend
  // This runs when element.setValue is true, indicating the backend wants to set a new value
  useEffect(() => {
    if (element.setValue && !processedSetValueRef.current) {
      // Mark this setValue as processed to avoid re-processing
      processedSetValueRef.current = true
      const val = element.value || ""
      setValue(val)
    }
  }, [element.setValue, element.value])

  // Reset the processed flag when element reference changes (new widget instance)
  useEffect(() => {
    processedSetValueRef.current = false
  }, [element])

  useEffect(() => {
    const handleDragEnter = (event: DragEvent): void => {
      event.preventDefault()
      event.stopPropagation()
      if (
        !fileDragged &&
        event.dataTransfer?.types.includes("Files") === true
      ) {
        setFileDragged(true)
      }
    }

    const handleDragLeave = (event: DragEvent): void => {
      event.preventDefault()
      event.stopPropagation()
      if (fileDragged) {
        // This check prevents the dropzone from flickering since the dragleave
        // event could fire when user is dragging within the window
        if (
          (event.clientX <= 0 && event.clientY <= 0) ||
          (event.clientX >= innerWidth && event.clientY >= innerHeight)
        ) {
          setFileDragged(false)
        }
      }
    }

    const handleDrop = (event: DragEvent): void => {
      event.preventDefault()
      event.stopPropagation()
      if (fileDragged) {
        setFileDragged(false)
      }
    }

    window.addEventListener("dragover", handleDragEnter)
    window.addEventListener("drop", handleDrop)
    window.addEventListener("dragleave", handleDragLeave)

    return () => {
      window.removeEventListener("dragover", handleDragEnter)
      window.removeEventListener("drop", handleDrop)
      window.removeEventListener("dragleave", handleDragLeave)
    }
  }, [fileDragged, innerWidth, innerHeight])

  /**
   * Renders the submit or stop button based on submit_mode state.
   *
   * The stop button only reflects the explicit `disabled` prop and
   * intentionally ignores `isDisabledDuringRun`: it must stay clickable while
   * the script runs so the user can actually stop it. The submit button, in
   * contrast, is disabled during the run via `isDisabledDuringRun`.
   */
  const renderActionButton = (): React.ReactElement =>
    showStopButton ? (
      <StyledSendIconButton
        $size={inputSize}
        onClick={handleStopClick}
        disabled={disabled}
        data-testid="stChatInputStopButton"
        aria-label="Stop script"
        primary
      >
        <Icon content={Stop} size="lg" color="inherit" />
      </StyledSendIconButton>
    ) : (
      <StyledSendIconButton
        $size={inputSize}
        onClick={handleSubmit}
        disabled={!dirty || disabled || isDisabledDuringRun || audioUploading}
        data-testid="stChatInputSubmitButton"
        aria-label="Send message"
        primary
      >
        <Icon content={ArrowUpward} size="lg" color="inherit" />
      </StyledSendIconButton>
    )

  const showDropzone = acceptFile !== AcceptFileValue.None && fileDragged
  const isRecording = controller.state === "recording"

  const showInstructions =
    !isRecording &&
    width > convertRemToPx(theme.breakpoints.hideWidgetDetails) &&
    maxChars > 0

  // Calculate minimum height for the textarea based on heightConfig.
  // Subtracts container padding and border from pixel height to get inner textarea height.
  const textareaMinHeight = useMemo((): string | undefined => {
    if (!heightConfig || heightConfig.useContent === true) {
      return undefined
    }
    if (heightConfig.useStretch === true) {
      return "100%"
    }
    if (heightConfig.pixelHeight && heightConfig.pixelHeight > 0) {
      const borderWidth = Number.parseInt(theme.sizes.borderWidth, 10) || 1
      const containerPadding =
        inputSize.bulky.paddingBlockPx * 2 + borderWidth * 2
      const adjustedHeight = Math.max(
        0,
        heightConfig.pixelHeight - containerPadding
      )
      return `${adjustedHeight}px`
    }
    return undefined
  }, [heightConfig, theme.sizes.borderWidth, inputSize.bulky.paddingBlockPx])
  const isStretchHeight = heightConfig?.useStretch ?? false
  // Height is explicitly configured via props (stretch or pixel), not from dynamic expansion
  const hasConfiguredHeight =
    isStretchHeight || (heightConfig?.pixelHeight ?? 0) > 0
  // Buttons should stick to bottom when:
  // - height is explicitly configured (stretch or pixel), OR
  // - textarea has dynamically expanded beyond single-line (user added newlines)
  const hasExpandedHeight = hasConfiguredHeight || autoExpand.isExtended

  return (
    <StyledChatInputContainer
      className="stChatInput"
      data-testid="stChatInput"
      ref={elementRef}
      isStretchHeight={isStretchHeight}
    >
      <InputSizeContext.Provider value={inputSize}>
        <StyledChatInput isStretchHeight={isStretchHeight} $size={inputSize}>
          {/* Dropzone overlay - shown when dragging files over */}
          {showDropzone && (
            <ChatFileUploadDropzone
              getRootProps={getRootProps}
              getInputProps={getInputProps}
              acceptFile={acceptFile}
            />
          )}

          {/* Files area - shown above input row when files are uploaded */}
          {acceptFile !== AcceptFileValue.None && files.length > 0 && (
            <StyledFilesArea>
              <UploadedFileChips
                items={[...files]}
                onDelete={deleteFile}
                onRetry={handleRetry}
              />
            </StyledFilesArea>
          )}

          {/* Main row - contains textarea and button clusters
            When expanded (hasExpandedHeight): column layout with textarea above toolbar row
            When not expanded: row layout (inline or stacked via flex-wrap)
            When recording: waveform replaces textarea inline with cancel/approve buttons */}
          <StyledInputRow
            isStacked={isStacked}
            hasExpandedHeight={hasExpandedHeight && !isRecording}
          >
            {/* Textarea - rendered first in expanded mode (column layout) */}
            {!isRecording && (
              <StyledTextareaWrapper
                isStacked={isStacked}
                hasExpandedHeight={hasExpandedHeight}
              >
                <StyledChatInputTextArea
                  $size={inputSize}
                  data-testid="stChatInputTextArea"
                  ref={chatInputRef}
                  value={value}
                  placeholder={placeholder}
                  onChange={handleChange}
                  onKeyDown={handleKeyDown}
                  onPaste={handlePaste}
                  aria-label={placeholder}
                  disabled={disabled || isDisabledDuringRun}
                  rows={1}
                  aria-describedby={
                    showInstructions ? "stChatInputInstructions" : undefined
                  }
                  $minHeight={
                    textareaMinHeight ?? theme.sizes.chatInputTextareaMinHeight
                  }
                  $height={
                    hasConfiguredHeight
                      ? "100%"
                      : autoExpand.isExtended
                        ? autoExpand.height
                        : "auto"
                  }
                  $maxHeight={
                    hasConfiguredHeight ? "none" : autoExpand.maxHeight
                  }
                />
              </StyledTextareaWrapper>
            )}

            {/* Keep this node mounted in every layout. WaveSurfer binds to it
              once, and a remount leaves later recordings drawing into a
              detached node. It is hidden while idle. While recording, the
              left cluster's `order: -1` places the waveform between the
              button clusters. */}
            <StyledWaveformContainer isRecording={isRecording}>
              <StyledChatAudioWave
                $size={inputSize}
                ref={waveformContainerRef}
                data-testid="stChatInputWaveform"
              />
            </StyledWaveformContainer>

            {/* Toolbar/buttons section - wrapped in StyledToolbarRow when expanded */}
            {hasExpandedHeight && !isRecording ? (
              <StyledToolbarRow>
                <StyledLeftCluster hasExpandedHeight>
                  {acceptFile !== AcceptFileValue.None && (
                    <ChatFileUploadButton
                      key={dropzoneResetCounter}
                      onDrop={dropHandler}
                      multiple={
                        acceptFile === AcceptFileValue.Multiple ||
                        acceptFile === AcceptFileValue.Directory
                      }
                      accept={getAccept(element.fileType)}
                      maxSize={maxFileSize}
                      acceptFile={acceptFile}
                      disabled={disabled || isDisabledDuringRun}
                      fileTypes={element.fileType}
                    />
                  )}
                </StyledLeftCluster>

                <StyledRightCluster>
                  {showInstructions && (
                    <StyledInputInstructions
                      onClick={focusInput}
                      id="stChatInputInstructions"
                    >
                      <InputInstructions
                        dirty={dirty}
                        value={value}
                        maxLength={maxChars}
                        type="chat"
                        inForm={false}
                        className="stChatInputInstructions"
                      />
                    </StyledInputInstructions>
                  )}
                  {acceptAudio &&
                    (recordingError !== null ? (
                      <Tooltip
                        content={recordingError}
                        placement={Placement.TOP}
                        error
                      >
                        <StyledSendIconButton
                          $size={inputSize}
                          onClick={handleMicClickVoid}
                          disabled={
                            disabled || isDisabledDuringRun || audioUploading
                          }
                          hasError
                          data-testid="stChatInputMicButton"
                          aria-label="Start recording"
                        >
                          <Icon
                            content={ErrorOutline}
                            size="xl"
                            color="inherit"
                          />
                        </StyledSendIconButton>
                      </Tooltip>
                    ) : (
                      <StyledSendIconButton
                        $size={inputSize}
                        onClick={handleMicClickVoid}
                        disabled={
                          disabled || isDisabledDuringRun || audioUploading
                        }
                        data-testid="stChatInputMicButton"
                        aria-label="Start recording"
                      >
                        <Icon content={MicNone} size="xl" color="inherit" />
                      </StyledSendIconButton>
                    ))}
                  {renderActionButton()}
                </StyledRightCluster>
              </StyledToolbarRow>
            ) : (
              <>
                <StyledLeftCluster hasExpandedHeight={false}>
                  {acceptFile !== AcceptFileValue.None && !isRecording && (
                    <ChatFileUploadButton
                      key={dropzoneResetCounter}
                      onDrop={dropHandler}
                      multiple={
                        acceptFile === AcceptFileValue.Multiple ||
                        acceptFile === AcceptFileValue.Directory
                      }
                      accept={getAccept(element.fileType)}
                      maxSize={maxFileSize}
                      acceptFile={acceptFile}
                      disabled={disabled || isDisabledDuringRun}
                      fileTypes={element.fileType}
                    />
                  )}
                </StyledLeftCluster>

                <StyledRightCluster>
                  {isRecording ? (
                    <>
                      <StyledSendIconButton
                        $size={inputSize}
                        onClick={handleRecordingCancel}
                        disabled={disabled || isDisabledDuringRun}
                        data-testid="stChatInputCancelButton"
                        aria-label="Cancel recording"
                      >
                        <Icon content={Close} size="lg" color="inherit" />
                      </StyledSendIconButton>
                      <StyledSendIconButton
                        $size={inputSize}
                        onClick={handleRecordingApproveVoid}
                        disabled={
                          disabled || isDisabledDuringRun || audioUploading
                        }
                        data-testid="stChatInputApproveButton"
                        aria-label="Submit recording"
                      >
                        {audioUploading ? (
                          <DynamicIcon size="lg" iconValue="spinner" />
                        ) : (
                          <Icon content={Check} size="lg" color="inherit" />
                        )}
                      </StyledSendIconButton>
                    </>
                  ) : (
                    <>
                      {showInstructions && (
                        <StyledInputInstructions
                          onClick={focusInput}
                          id="stChatInputInstructions"
                        >
                          <InputInstructions
                            dirty={dirty}
                            value={value}
                            maxLength={maxChars}
                            type="chat"
                            inForm={false}
                            className="stChatInputInstructions"
                          />
                        </StyledInputInstructions>
                      )}
                      {acceptAudio &&
                        (recordingError !== null ? (
                          <Tooltip
                            content={recordingError}
                            placement={Placement.TOP}
                            error
                          >
                            <StyledSendIconButton
                              $size={inputSize}
                              onClick={handleMicClickVoid}
                              disabled={
                                disabled ||
                                isDisabledDuringRun ||
                                audioUploading
                              }
                              hasError
                              data-testid="stChatInputMicButton"
                              aria-label="Start recording"
                            >
                              <Icon
                                content={ErrorOutline}
                                size="xl"
                                color="inherit"
                              />
                            </StyledSendIconButton>
                          </Tooltip>
                        ) : (
                          <StyledSendIconButton
                            $size={inputSize}
                            onClick={handleMicClickVoid}
                            disabled={
                              disabled || isDisabledDuringRun || audioUploading
                            }
                            data-testid="stChatInputMicButton"
                            aria-label="Start recording"
                          >
                            <Icon
                              content={MicNone}
                              size="xl"
                              color="inherit"
                            />
                          </StyledSendIconButton>
                        ))}
                      {renderActionButton()}
                    </>
                  )}
                </StyledRightCluster>
              </>
            )}
          </StyledInputRow>
        </StyledChatInput>
      </InputSizeContext.Provider>
    </StyledChatInputContainer>
  )
}

export default memo(ChatInput)
