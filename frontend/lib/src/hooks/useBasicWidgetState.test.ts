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

import { act, renderHook } from "@testing-library/react"
import type { Mock } from "vitest"

import { WidgetStateManager } from "~lib/WidgetStateManager"

import {
  type QueryParamBindingConfig,
  useBasicWidgetState,
  type ValueWithSource,
} from "./useBasicWidgetState"

// Mock proto interface for testing
interface MockProto {
  formId: string
  setValue: boolean
  id: string
  value: string | number | string[] | number[]
  default: string | number | string[] | number[]
}

// Helper functions for the hook
type MockValue = string | number | string[] | number[]
const getStateFromWidgetMgr = vi.fn(
  (_wm: WidgetStateManager, _el: MockProto): MockValue | undefined => undefined
)

const getCurrStateFromProto = vi.fn((el: MockProto) => el.value)

const getDefaultStateFromProto = vi.fn((el: MockProto) => el.default)

const updateWidgetMgrState = vi.fn(
  (
    _el: MockProto,
    _wm: WidgetStateManager,
    _vws: ValueWithSource<string | number | string[] | number[]>,
    _fragmentId: string | undefined
  ) => {}
)

describe("useBasicWidgetState - getDefaultState logic", () => {
  let widgetMgr: WidgetStateManager

  beforeEach(() => {
    vi.clearAllMocks()
    widgetMgr = new WidgetStateManager({
      formsDataChanged: vi.fn(),
      sendRerunBackMsg: vi.fn(),
    })
  })

  describe("setValue behavior", () => {
    it("uses currValue when setValue is true", () => {
      const element: MockProto = {
        formId: "",
        setValue: true,
        id: "widget-1",
        value: "url-seeded-value",
        default: "default-value",
      }

      const { result } = renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        })
      )

      // When setValue is true, the hook should use getCurrStateFromProto
      expect(result.current[0]).toBe("url-seeded-value")
    })

    it("uses defaultValue when setValue is false", () => {
      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-2",
        value: "some-value",
        default: "default-value",
      }

      const { result } = renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        })
      )

      // When setValue is false, always use defaultValue
      expect(result.current[0]).toBe("default-value")
    })

    it("uses defaultValue when setValue is false even if values differ", () => {
      // This is the key behavior change: we no longer infer seeding from
      // value != default. Instead, we rely on WidgetStateManager to persist
      // values across React Strict Mode remounts.
      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-3",
        value: "different-value",
        default: "default-value",
      }

      const { result } = renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        })
      )

      expect(result.current[0]).toBe("default-value")
    })
  })

  describe("WidgetStateManager takes precedence over getDefaultState", () => {
    it("uses WidgetStateManager value when setValue is false", () => {
      // When WidgetStateManager has a value and setValue is false,
      // WidgetStateManager value takes precedence over getDefaultStateFromProto
      const storedValue = "stored-in-widget-mgr"
      getStateFromWidgetMgr.mockReturnValueOnce(storedValue)

      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-4",
        value: "proto-value",
        default: "default-value",
      }

      const { result } = renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        })
      )

      // WidgetStateManager value wins when setValue is false
      expect(result.current[0]).toBe(storedValue)
    })

    it("setValue=true updates state even if WidgetStateManager has a value", () => {
      // When setValue is true, the backend is explicitly setting a new value
      // (e.g., from session_state update), so it should override cached value
      const storedValue = "stored-in-widget-mgr"
      getStateFromWidgetMgr.mockReturnValueOnce(storedValue)

      const element: MockProto = {
        formId: "",
        setValue: true,
        id: "widget-5",
        value: "new-backend-value",
        default: "default-value",
      }

      const { result } = renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        })
      )

      // setValue=true means backend is setting a new value, which should win
      expect(result.current[0]).toBe("new-backend-value")
    })
  })

  describe("array values", () => {
    it("uses currValue array when setValue is true", () => {
      const element: MockProto = {
        formId: "",
        setValue: true,
        id: "widget-6",
        value: [3, 4, 5],
        default: [1, 2],
      }

      const { result } = renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        })
      )

      expect(result.current[0]).toEqual([3, 4, 5])
    })

    it("uses defaultValue array when setValue is false", () => {
      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-7",
        value: [3, 4, 5],
        default: [1, 2],
      }

      const { result } = renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        })
      )

      expect(result.current[0]).toEqual([1, 2])
    })
  })

  describe("numeric values", () => {
    it("uses currValue when setValue is true", () => {
      const element: MockProto = {
        formId: "",
        setValue: true,
        id: "widget-8",
        value: 42,
        default: 0,
      }

      const { result } = renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        })
      )

      expect(result.current[0]).toBe(42)
    })

    it("uses defaultValue when setValue is false", () => {
      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-9",
        value: 42,
        default: 0,
      }

      const { result } = renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        })
      )

      expect(result.current[0]).toBe(0)
    })
  })

  describe("form clear behavior", () => {
    it("runs callback when resetValueAndRunCallback is configured", () => {
      const onFormCleared = vi.fn()

      const element: MockProto = {
        formId: "form-1",
        setValue: false,
        id: "widget-10",
        value: "curr-value",
        default: "default-value",
      }

      renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueAndRunCallback",
          onFormCleared,
        })
      )

      act(() => {
        widgetMgr.setFormSubmitBehaviors("form-1", true)
        widgetMgr.submitForm("form-1", undefined)
      })

      expect(onFormCleared).toHaveBeenCalledTimes(1)
    })

    it("resets value to default with resetValueOnly", () => {
      const element: MockProto = {
        formId: "form-2",
        setValue: false,
        id: "widget-11",
        value: "curr-value",
        default: "default-value",
      }

      renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        })
      )

      updateWidgetMgrState.mockClear()

      act(() => {
        widgetMgr.setFormSubmitBehaviors("form-2", true)
        widgetMgr.submitForm("form-2", undefined)
      })

      expect(updateWidgetMgrState).toHaveBeenCalledWith(
        element,
        widgetMgr,
        { value: "default-value", fromUser: true },
        undefined
      )
    })

    it("forwards non-undefined fragmentId to WidgetStateManager updates", () => {
      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-12",
        value: "curr-value",
        default: "default-value",
      }

      const fragmentId = "fragment-123"
      const { result } = renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId,
          formClearBehavior: "resetValueOnly",
        })
      )

      updateWidgetMgrState.mockClear()

      act(() => {
        result.current[1]({ value: "new-value", fromUser: true })
      })

      expect(updateWidgetMgrState).toHaveBeenCalledWith(
        element,
        widgetMgr,
        { value: "new-value", fromUser: true },
        fragmentId
      )
    })
  })

  describe("remount with a value staged in a form", () => {
    const element: MockProto = {
      formId: "form-4",
      setValue: false,
      id: "widget-14",
      value: "",
      default: "",
    }
    const readString = (
      wm: WidgetStateManager,
      el: MockProto
    ): MockValue | undefined => wm.getStringValue(el)
    const writeString = (
      el: MockProto,
      wm: WidgetStateManager,
      vws: ValueWithSource<MockValue>
    ): void => {
      wm.setStringValue(el.id, vws.value as string, {
        formId: el.formId,
        fromUser: vws.fromUser,
        fragmentId: undefined,
      })
    }
    const mount = (el: MockProto = element): void => {
      renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr: readString,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState: writeString,
          element: el,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        })
      )
    }
    const sentValue = (el: MockProto = element): string | null | undefined =>
      widgetMgr.getActiveWidgetStates(new Set([el.id])).widgets[0]?.stringValue

    it("keeps the staged value out of the next rerun", () => {
      widgetMgr.setStringValue(element.id, "submitted", {
        formId: element.formId,
        fromUser: false,
        fragmentId: undefined,
      })
      widgetMgr.setStringValue(element.id, "staged", {
        formId: element.formId,
        fromUser: true,
        fragmentId: undefined,
      })

      mount()

      // A rerun still sends the submitted value, and the form keeps the
      // staged one for its submit.
      expect(sentValue()).toBe("submitted")
      expect(widgetMgr.hasPendingFormValue(element)).toBe(true)
      act(() => {
        widgetMgr.submitForm(element.formId, undefined)
      })
      expect(sentValue()).toBe("staged")
    })

    it("still writes its default when nothing is staged", () => {
      const withDefault: MockProto = {
        ...element,
        id: "widget-15",
        default: "the default",
      }

      mount(withDefault)

      // The default is written as a server value, so the next rerun sends it,
      // and the form holds nothing for its submit.
      expect(sentValue(withDefault)).toBe("the default")
      expect(widgetMgr.hasPendingFormValue(withDefault)).toBe(false)
    })
  })

  describe("query param binding integration", () => {
    it("registers binding when queryParamBinding config is provided", () => {
      const registerSpy = vi.spyOn(widgetMgr, "registerQueryParamBinding")

      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-with-binding",
        value: "test",
        default: "default",
      }

      const queryParamBinding: QueryParamBindingConfig = {
        paramKey: "my_param",
        valueType: "string_value",
        clearable: false,
      }

      renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
          queryParamBinding,
        })
      )

      expect(registerSpy).toHaveBeenCalledWith(
        "widget-with-binding",
        "my_param",
        "string_value",
        "default",
        false,
        undefined
      )
    })

    it("does not register binding when queryParamBinding is undefined", () => {
      const registerSpy = vi.spyOn(widgetMgr, "registerQueryParamBinding")

      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-no-binding",
        value: "test",
        default: "default",
      }

      renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
          // No queryParamBinding
        })
      )

      expect(registerSpy).not.toHaveBeenCalled()
    })

    it("unregisters binding on unmount", () => {
      const unregisterSpy = vi.spyOn(widgetMgr, "unregisterQueryParamBinding")

      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-unmount-test",
        value: "test",
        default: "default",
      }

      const queryParamBinding: QueryParamBindingConfig = {
        paramKey: "unmount_param",
        valueType: "bool_value",
        clearable: false,
      }

      const { unmount } = renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
          queryParamBinding,
        })
      )

      // Clear any calls from React Strict Mode's initial mount/unmount/remount cycle
      unregisterSpy.mockClear()

      unmount()

      expect(unregisterSpy).toHaveBeenCalledWith("widget-unmount-test")
    })

    it("passes urlFormat correctly", () => {
      const registerSpy = vi.spyOn(widgetMgr, "registerQueryParamBinding")

      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-with-format",
        value: "hello",
        default: "hello",
      }

      const queryParamBinding: QueryParamBindingConfig = {
        paramKey: "greeting",
        valueType: "string_value",
        clearable: false,
        urlFormat: "comma",
      }

      renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
          queryParamBinding,
        })
      )

      expect(registerSpy).toHaveBeenCalledWith(
        "widget-with-format",
        "greeting",
        "string_value",
        "hello",
        false,
        "comma"
      )
    })

    it("uses urlDefault when provided instead of getDefaultStateFromProto", () => {
      const registerSpy = vi.spyOn(widgetMgr, "registerQueryParamBinding")

      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-with-url-default",
        value: 0,
        default: 0,
      }

      const queryParamBinding: QueryParamBindingConfig = {
        paramKey: "color",
        valueType: "string_array_value",
        clearable: false,
        urlFormat: "repeated",
        urlDefault: ["Red"],
      }

      renderHook(() =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
          queryParamBinding,
        })
      )

      expect(registerSpy).toHaveBeenCalledWith(
        "widget-with-url-default",
        "color",
        "string_array_value",
        ["Red"],
        false,
        "repeated"
      )
    })

    it("does not re-register when urlDefault is a new reference with same value", () => {
      const registerSpy = vi.spyOn(widgetMgr, "registerQueryParamBinding")

      const element: MockProto = {
        formId: "",
        setValue: false,
        id: "widget-stable-default",
        value: 0,
        default: 0,
      }

      const { rerender } = renderHook(
        ({ binding }) =>
          useBasicWidgetState({
            getStateFromWidgetMgr,
            getCurrStateFromProto,
            getDefaultStateFromProto,
            updateWidgetMgrState,
            element,
            widgetMgr,
            fragmentId: undefined,
            formClearBehavior: "resetValueOnly",
            queryParamBinding: binding,
          }),
        {
          initialProps: {
            binding: {
              paramKey: "color",
              valueType: "string_array_value" as const,
              clearable: false,
              urlFormat: "repeated" as const,
              urlDefault: ["Red"],
            },
          },
        }
      )

      expect(registerSpy).toHaveBeenCalledTimes(1)

      // Re-render with a new array reference containing the same value
      rerender({
        binding: {
          paramKey: "color",
          valueType: "string_array_value" as const,
          clearable: false,
          urlFormat: "repeated" as const,
          urlDefault: ["Red"],
        },
      })

      expect(registerSpy).toHaveBeenCalledTimes(1)
    })
  })
})

describe("useBasicWidgetState - shouldApplyIncomingValue", () => {
  let widgetMgr: WidgetStateManager

  beforeEach(() => {
    vi.clearAllMocks()
    widgetMgr = new WidgetStateManager({
      formsDataChanged: vi.fn(),
      sendRerunBackMsg: vi.fn(),
    })
  })

  it("skips updateWidgetMgrState when the predicate returns false", () => {
    const element: MockProto = {
      formId: "",
      setValue: false,
      id: "widget-skip",
      value: "initial",
      default: "default-value",
    }
    const shouldApplyIncomingValue = vi.fn(() => false)

    const { rerender } = renderHook(
      ({ el }: { el: MockProto }) =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element: el,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
          shouldApplyIncomingValue,
        }),
      { initialProps: { el: element } }
    )

    updateWidgetMgrState.mockClear()
    const incoming = {
      ...element,
      setValue: true,
      value: "stale",
    }
    rerender({ el: incoming })

    expect(shouldApplyIncomingValue).toHaveBeenCalledWith("stale")
    expect(updateWidgetMgrState).not.toHaveBeenCalled()
    expect(incoming.setValue).toBe(false)
  })

  it("applies incoming values when the predicate returns true", () => {
    const element: MockProto = {
      formId: "",
      setValue: false,
      id: "widget-apply",
      value: "initial",
      default: "default-value",
    }
    const shouldApplyIncomingValue = vi.fn(() => true)

    const { rerender } = renderHook(
      ({ el }: { el: MockProto }) =>
        useBasicWidgetState({
          getStateFromWidgetMgr,
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState,
          element: el,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
          shouldApplyIncomingValue,
        }),
      { initialProps: { el: element } }
    )

    updateWidgetMgrState.mockClear()
    const incoming = {
      ...element,
      setValue: true,
      value: "fresh",
    }
    rerender({ el: incoming })

    expect(shouldApplyIncomingValue).toHaveBeenCalledWith("fresh")
    expect(updateWidgetMgrState).toHaveBeenCalledWith(
      incoming,
      widgetMgr,
      { value: "fresh", fromUser: false },
      undefined
    )
    expect(incoming.setValue).toBe(false)
  })
})

describe("useBasicWidgetState - in-flight value", () => {
  let widgetMgr: WidgetStateManager

  beforeEach(() => {
    vi.clearAllMocks()
    widgetMgr = new WidgetStateManager({
      formsDataChanged: vi.fn(),
      sendRerunBackMsg: vi.fn(),
    })
  })

  it("returns the committed value on the same render as setValueWithSource", () => {
    const seen: MockValue[] = []
    const element: MockProto = {
      formId: "",
      setValue: false,
      id: "widget-inflight",
      value: "proto",
      default: "default-value",
    }

    const { result } = renderHook(() => {
      const state = useBasicWidgetState({
        getStateFromWidgetMgr,
        getCurrStateFromProto,
        getDefaultStateFromProto,
        updateWidgetMgrState,
        element,
        widgetMgr,
        fragmentId: undefined,
        formClearBehavior: "resetValueOnly",
      })
      seen.push(state[0])
      return state
    })

    seen.length = 0
    act(() => {
      result.current[1]({ value: "committed", fromUser: true })
    })

    // Not "default-value" then "committed": the hook must not lag one effect
    // behind, or useUpdateUiValue would flash the previous widget value.
    expect(seen[0]).toBe("committed")
  })
})

describe("useBasicWidgetState - form staged state on setValue", () => {
  let widgetMgr: WidgetStateManager
  let sendRerunBackMsg: Mock

  const updateStringState = (
    el: MockProto,
    wm: WidgetStateManager,
    vws: ValueWithSource<MockValue>,
    fragmentId: string | undefined
  ): void => {
    wm.setStringValue(el.id, vws.value as string, {
      formId: el.formId,
      fragmentId,
      fromUser: vws.fromUser,
    })
  }

  beforeEach(() => {
    vi.clearAllMocks()
    sendRerunBackMsg = vi.fn()
    widgetMgr = new WidgetStateManager({
      formsDataChanged: vi.fn(),
      sendRerunBackMsg,
    })
  })

  it("clears staged form state when setValue is applied so submit matches displayed value", () => {
    const formId = "form-1"
    const elementId = "select-1"

    const initial: MockProto = {
      formId,
      setValue: false,
      id: elementId,
      value: "Stable",
      default: "Stable",
    }

    const { result, rerender } = renderHook(
      ({ el }: { el: MockProto }) =>
        useBasicWidgetState({
          getStateFromWidgetMgr: (wm, e) => wm.getStringValue(e),
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState: updateStringState,
          element: el,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
        }),
      { initialProps: { el: initial } }
    )

    // Stage "Beta" in the form without submitting.
    act(() => {
      result.current[1]({ value: "Beta", fromUser: true })
    })
    expect(result.current[0]).toBe("Beta")
    expect(widgetMgr.getStringValue({ id: elementId, formId })).toBe("Beta")

    // Server sends setValue=true renaming the committed option to "Estable".
    rerender({
      el: {
        ...initial,
        setValue: true,
        value: "Estable",
      },
    })

    expect(result.current[0]).toBe("Estable")
    expect(widgetMgr.getStringValue({ id: elementId, formId })).toBe("Estable")

    // Submitting the form must send "Estable" (what is displayed), not "Beta".
    act(() => {
      widgetMgr.submitForm(formId, undefined)
    })
    expect(sendRerunBackMsg).toHaveBeenCalledTimes(1)
    const widgets = sendRerunBackMsg.mock.calls[0][0].widgets as {
      id: string
      stringValue?: string
    }[]
    expect(widgets.find(w => w.id === elementId)?.stringValue).toBe("Estable")
  })

  it("keeps staged form state when shouldApplyIncomingValue rejects setValue", () => {
    const formId = "form-2"
    const elementId = "select-2"

    const initial: MockProto = {
      formId,
      setValue: false,
      id: elementId,
      value: "Stable",
      default: "Stable",
    }

    const { result, rerender } = renderHook(
      ({ el }: { el: MockProto }) =>
        useBasicWidgetState({
          getStateFromWidgetMgr: (wm, e) => wm.getStringValue(e),
          getCurrStateFromProto,
          getDefaultStateFromProto,
          updateWidgetMgrState: updateStringState,
          element: el,
          widgetMgr,
          fragmentId: undefined,
          formClearBehavior: "resetValueOnly",
          shouldApplyIncomingValue: () => false,
        }),
      { initialProps: { el: initial } }
    )

    act(() => {
      result.current[1]({ value: "Beta", fromUser: true })
    })

    rerender({
      el: {
        ...initial,
        setValue: true,
        value: "Estable",
      },
    })

    expect(result.current[0]).toBe("Beta")
    expect(widgetMgr.getStringValue({ id: elementId, formId })).toBe("Beta")
  })
})
