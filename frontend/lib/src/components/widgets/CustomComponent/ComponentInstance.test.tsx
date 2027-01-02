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

import { act, screen } from "@testing-library/react"
import { getLogger } from "loglevel"
import type { Mock, MockInstance } from "vitest"

import {
  ComponentInstance as ComponentInstanceProto,
  SpecialArg,
} from "@streamlit/protobuf"

import * as UseResizeObserver from "~lib/hooks/useResizeObserver"
import { mockEndpoints } from "~lib/mocks/mocks"
import { mockTheme } from "~lib/mocks/mockTheme"
import { renderWithContexts } from "~lib/test_util"
import { bgColorToBaseString, toExportedTheme } from "~lib/theme/utils"
import {
  DEFAULT_IFRAME_FEATURE_POLICY,
  DEFAULT_IFRAME_SANDBOX_POLICY,
} from "~lib/util/IFrameUtil"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import ComponentInstance, {
  COMPONENT_READY_WARNING_TIME_MS,
} from "./ComponentInstance"
import { ComponentRegistry } from "./ComponentRegistry"
import {
  LOG as componentUtilsLog,
  CUSTOM_COMPONENT_API_VERSION,
} from "./componentUtils"
import { ComponentMessageType, StreamlitMessageType } from "./enums"

// We have some timeouts that we want to use fake timers for.
vi.useFakeTimers()

// Mock uri utils and StreamlitConfig
vi.mock("@streamlit/utils", async () => {
  const actualModule = await vi.importActual("@streamlit/utils")
  const mockedBuildHttpUri = vi.fn().mockImplementation(() => "registry/url")

  return {
    ...actualModule,
    buildHttpUri: mockedBuildHttpUri,
    get StreamlitConfig() {
      return globalThis.__mockStreamlitConfig
    },
  }
})

// Mock our WidgetStateManager
vi.mock("~lib/WidgetStateManager")

const MOCK_COMPONENT_URL = "http://a.mock.url"
const MOCK_WIDGET_ID = "mock_widget_id"
const MOCK_COMPONENT_NAME = "mock_component_name"

/** Dispatch a window MessageEvent inside act() so ComponentInstance state updates flush. */
const dispatchMessageEvent = (event: MessageEvent): void => {
  act(() => {
    window.dispatchEvent(event)
  })
}

/** Dispatch a Streamlit component message that originates from `iframe`. */
const dispatchIframeMessage = (
  iframe: HTMLElement,
  data: Record<string, unknown>
): void =>
  dispatchMessageEvent(
    new MessageEvent("message", {
      data: { isStreamlitMessage: true, apiVersion: 1, ...data },
      source: (iframe as HTMLIFrameElement).contentWindow,
    })
  )

describe("ComponentInstance", () => {
  let logWarnSpy: MockInstance
  const getComponentRegistry = (): ComponentRegistry => {
    return new ComponentRegistry(mockEndpoints())
  }

  beforeEach(() => {
    // Clear our class mocks
    const mockWidgetStateManager = WidgetStateManager as unknown as Mock
    mockWidgetStateManager.mockClear()

    logWarnSpy = vi
      .spyOn(componentUtilsLog, "warn")
      .mockImplementation(() => {})

    vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
      elementRef: { current: null },
      values: [250],
    })
  })

  afterEach(() => {
    globalThis.__mockStreamlitConfig = {}
  })

  it("registers a message listener on render", () => {
    const componentRegistry = getComponentRegistry()
    const registerListener = vi.spyOn(componentRegistry, "registerListener")
    renderWithContexts(
      <ComponentInstance
        element={createElementProp()}
        disabled={false}
        widgetMgr={
          new WidgetStateManager({
            sendRerunBackMsg: vi.fn(),
            formsDataChanged: vi.fn(),
          })
        }
        componentRegistry={componentRegistry}
      />
    )
    expect(registerListener).toHaveBeenCalledTimes(1)
  })

  it("deregisters its message listener on rerender", () => {
    const componentRegistry = getComponentRegistry()
    const deregisterListener = vi.spyOn(
      componentRegistry,
      "deregisterListener"
    )
    const { unmount } = renderWithContexts(
      <ComponentInstance
        element={createElementProp()}
        disabled={false}
        widgetMgr={
          new WidgetStateManager({
            sendRerunBackMsg: vi.fn(),
            formsDataChanged: vi.fn(),
          })
        }
        componentRegistry={componentRegistry}
      />
    )
    unmount()
    expect(deregisterListener).toHaveBeenCalledTimes(1)
  })

  it("renders its iframe correctly", () => {
    const componentRegistry = getComponentRegistry()
    renderWithContexts(
      <ComponentInstance
        element={createElementProp()}
        disabled={false}
        widgetMgr={
          new WidgetStateManager({
            sendRerunBackMsg: vi.fn(),
            formsDataChanged: vi.fn(),
          })
        }
        componentRegistry={componentRegistry}
      />
    )
    const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
    expect(iframe).toHaveAttribute(
      "src",
      "http://a.mock.url?streamlitUrl=http%3A%2F%2Flocalhost%3A3000%2F"
    )
    expect(iframe).toHaveAttribute("allow", DEFAULT_IFRAME_FEATURE_POLICY)
    expect(iframe).toHaveAttribute("sandbox", DEFAULT_IFRAME_SANDBOX_POLICY)
    expect(iframe).toHaveClass("stCustomComponentV1")
  })

  it("Gets URL from componentRegistry if one is not set in proto", () => {
    const componentRegistry = getComponentRegistry()
    // @ts-expect-error - accessing private properties for testing
    componentRegistry.endpoints.buildComponentURL = vi
      .fn()
      .mockImplementation(() => "http://another.mock.url")

    renderWithContexts(
      <ComponentInstance
        element={createElementProp({}, [], { url: undefined })}
        disabled={false}
        widgetMgr={
          new WidgetStateManager({
            sendRerunBackMsg: vi.fn(),
            formsDataChanged: vi.fn(),
          })
        }
        componentRegistry={componentRegistry}
      />
    )
    const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
    expect(iframe).toHaveAttribute(
      "src",
      "http://another.mock.url?streamlitUrl=http%3A%2F%2Flocalhost%3A3000%2F"
    )
  })

  it("includes StreamlitConfig.CUSTOM_COMPONENT_CLIENT_ID in queryString if set", () => {
    globalThis.__mockStreamlitConfig.CUSTOM_COMPONENT_CLIENT_ID = "foobar"
    const componentRegistry = getComponentRegistry()
    renderWithContexts(
      <ComponentInstance
        element={createElementProp()}
        disabled={false}
        widgetMgr={
          new WidgetStateManager({
            sendRerunBackMsg: vi.fn(),
            formsDataChanged: vi.fn(),
          })
        }
        componentRegistry={componentRegistry}
      />
    )
    const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
    expect(iframe).toHaveAttribute(
      "src",
      "http://a.mock.url?__streamlit_parent_client_id=foobar&streamlitUrl=http%3A%2F%2Flocalhost%3A3000%2F"
    )
  })

  it("displays a skeleton initially with a certain height", () => {
    const componentRegistry = getComponentRegistry()
    renderWithContexts(
      <ComponentInstance
        element={createElementProp()}
        disabled={false}
        widgetMgr={
          new WidgetStateManager({
            sendRerunBackMsg: vi.fn(),
            formsDataChanged: vi.fn(),
          })
        }
        componentRegistry={componentRegistry}
      />
    )
    const skeleton = screen.getByTestId("stSkeleton")
    expect(skeleton).toBeInTheDocument()
    // Defaults to the standard widget height (theme.sizes.minElementHeight).
    expect(skeleton).toHaveStyle("height: 2.5rem")

    const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
    expect(iframe).toHaveAttribute("height", "0")
  })

  it("will not displays a skeleton when height is explicitly set to 0", () => {
    const componentRegistry = getComponentRegistry()
    renderWithContexts(
      <ComponentInstance
        element={createElementProp({ height: 0 })}
        disabled={false}
        widgetMgr={
          new WidgetStateManager({
            sendRerunBackMsg: vi.fn(),
            formsDataChanged: vi.fn(),
          })
        }
        componentRegistry={componentRegistry}
      />
    )
    expect(screen.queryByTestId("stSkeleton")).not.toBeInTheDocument()

    const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
    expect(iframe).toHaveAttribute("height", "0")
  })

  it("uses a numeric height kwarg as the initial iframe height", () => {
    const componentRegistry = getComponentRegistry()
    renderWithContexts(
      <ComponentInstance
        element={createElementProp({ height: 100 })}
        disabled={false}
        widgetMgr={
          new WidgetStateManager({
            sendRerunBackMsg: vi.fn(),
            formsDataChanged: vi.fn(),
          })
        }
        componentRegistry={componentRegistry}
      />
    )
    const skeleton = screen.getByTestId("stSkeleton")
    expect(skeleton).toHaveStyle("height: 100px")

    const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
    expect(iframe).toHaveAttribute("height", "100")
  })

  it("uses a numeric string height kwarg as the initial iframe height", () => {
    const componentRegistry = getComponentRegistry()
    renderWithContexts(
      <ComponentInstance
        element={createElementProp({ height: "100" })}
        disabled={false}
        widgetMgr={
          new WidgetStateManager({
            sendRerunBackMsg: vi.fn(),
            formsDataChanged: vi.fn(),
          })
        }
        componentRegistry={componentRegistry}
      />
    )
    const skeleton = screen.getByTestId("stSkeleton")
    expect(skeleton).toHaveStyle("height: 100px")

    const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
    expect(iframe).toHaveAttribute("height", "100")
  })

  it("treats a non-numeric string height kwarg as unspecified", () => {
    const componentRegistry = getComponentRegistry()
    renderWithContexts(
      <ComponentInstance
        element={createElementProp({ height: "stretch" })}
        disabled={false}
        widgetMgr={
          new WidgetStateManager({
            sendRerunBackMsg: vi.fn(),
            formsDataChanged: vi.fn(),
          })
        }
        componentRegistry={componentRegistry}
      />
    )
    const skeleton = screen.getByTestId("stSkeleton")
    expect(skeleton).toHaveStyle("height: 2.5rem")

    const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
    expect(iframe).toHaveAttribute("height", "0")
  })

  describe("COMPONENT_READY handler", () => {
    it("posts a RENDER message to the iframe", () => {
      const jsonArgs = { foo: "string", bar: 5 }
      const componentRegistry = getComponentRegistry()
      renderWithContexts(
        <ComponentInstance
          element={createElementProp(jsonArgs)}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )
      const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
      // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
      const postMessage = vi.spyOn(iframe.contentWindow, "postMessage")
      // SET COMPONENT_READY
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: 1,
            type: ComponentMessageType.COMPONENT_READY,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )
      expect(postMessage).toHaveBeenCalledWith(renderMsg(jsonArgs, []), "*")
    })

    it("hides the skeleton and maintains iframe height of 0", () => {
      const componentRegistry = getComponentRegistry()
      renderWithContexts(
        <ComponentInstance
          element={createElementProp()}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )

      const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)

      // SET COMPONENT_READY
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: 1,
            type: ComponentMessageType.COMPONENT_READY,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )
      expect(screen.queryByTestId("stSkeleton")).not.toBeInTheDocument()
      expect(iframe).toHaveAttribute("height", "0")
    })

    it("prevents RENDER message until component is ready", () => {
      const jsonArgs = { foo: "string", bar: 5 }
      const componentRegistry = getComponentRegistry()
      renderWithContexts(
        <ComponentInstance
          element={createElementProp(jsonArgs)}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )
      const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
      // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
      const postMessage = vi.spyOn(iframe.contentWindow, "postMessage")
      expect(postMessage).toHaveBeenCalledTimes(0)
    })

    it("can be called multiple times", () => {
      // It's not an error for a component to call READY multiple times.
      // (This can happen during development, when the component's devserver
      // reloads.)
      const jsonArgs = { foo: "string", bar: 5 }
      const componentRegistry = getComponentRegistry()
      renderWithContexts(
        <ComponentInstance
          element={createElementProp(jsonArgs)}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )
      const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
      // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
      const postMessage = vi.spyOn(iframe.contentWindow, "postMessage")
      // SET COMPONENT_READY
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: 1,
            type: ComponentMessageType.COMPONENT_READY,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )
      // SET COMPONENT_READY
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: 1,
            type: ComponentMessageType.COMPONENT_READY,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )
      expect(postMessage).toHaveBeenCalledTimes(2)
    })

    it("send render message whenever the args change and the component is ready", () => {
      let jsonArgs = { foo: "string", bar: 5 }
      const componentRegistry = getComponentRegistry()
      const { rerender } = renderWithContexts(
        <ComponentInstance
          element={createElementProp(jsonArgs)}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )
      const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
      // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
      const postMessage = vi.spyOn(iframe.contentWindow, "postMessage")
      // SET COMPONENT_READY
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: 1,
            type: ComponentMessageType.COMPONENT_READY,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )
      jsonArgs = { foo: "string", bar: 10 }
      rerender(
        <ComponentInstance
          element={createElementProp(jsonArgs)}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )

      expect(postMessage).toHaveBeenCalledTimes(2)
    })

    it("send render message when viewport changes", () => {
      let width = 100
      vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
        elementRef: { current: null },
        values: [width],
      })

      const jsonArgs = { foo: "string", bar: 5 }
      const componentRegistry = getComponentRegistry()
      const { rerender } = renderWithContexts(
        <ComponentInstance
          element={createElementProp(jsonArgs)}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )
      const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
      // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
      const postMessage = vi.spyOn(iframe.contentWindow, "postMessage")
      // SET COMPONENT_READY
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: 1,
            type: ComponentMessageType.COMPONENT_READY,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )
      width = width + 1

      // Update the spy to return the new width
      vi.spyOn(UseResizeObserver, "useResizeObserver").mockReturnValue({
        elementRef: { current: null },
        values: [width],
      })

      rerender(
        <ComponentInstance
          element={createElementProp(jsonArgs)}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )

      expect(postMessage).toHaveBeenCalledTimes(2)
    })

    it("errors on unrecognized API version", () => {
      const badAPIVersion = CUSTOM_COMPONENT_API_VERSION + 1
      const jsonArgs = { foo: "string", bar: 5 }
      const componentRegistry = getComponentRegistry()
      renderWithContexts(
        <ComponentInstance
          element={createElementProp(jsonArgs)}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )
      const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
      // SET COMPONENT_READY
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: badAPIVersion,
            type: ComponentMessageType.COMPONENT_READY,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )
      expect(screen.getByTestId("stAlertContentError")).toBeVisible()
    })

    it("errors on unrecognized special args", () => {
      const jsonArgs = {}
      const element = createElementProp(jsonArgs, [
        new SpecialArg({ key: "foo" }),
      ])
      const componentRegistry = getComponentRegistry()
      renderWithContexts(
        <ComponentInstance
          element={element}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )
      expect(
        screen.getByText("Unrecognized SpecialArg type: undefined")
      ).toBeVisible()
    })

    it("warns if COMPONENT_READY hasn't been received after a timeout", async () => {
      const componentRegistry = getComponentRegistry()
      renderWithContexts(
        <ComponentInstance
          element={createElementProp()}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )
      // Advance past our warning timeout, and force a re-render.
      await act(() => vi.advanceTimersByTime(COMPONENT_READY_WARNING_TIME_MS))

      expect(
        screen.getByText(/The app is attempting to load the component from/)
      ).toBeVisible()
    })

    it("blames missing frontend assets in the timeout warning when no url is set", async () => {
      const componentRegistry = getComponentRegistry()
      vi.spyOn(componentRegistry, "getComponentURL").mockReturnValue(
        "http://registry.mock.url"
      )
      renderWithContexts(
        <ComponentInstance
          element={createElementProp({}, [], { url: undefined })}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )
      expect(
        screen.queryByText(/trouble accessing the component frontend assets/)
      ).not.toBeInTheDocument()

      await act(() => vi.advanceTimersByTime(COMPONENT_READY_WARNING_TIME_MS))

      expect(
        screen.getByText(/trouble accessing the component frontend assets/)
      ).toBeVisible()
      expect(
        screen.queryByText(/The app is attempting to load the component from/)
      ).not.toBeInTheDocument()
    })

    it("sends the current dataframe args when the JSON args change", () => {
      const firstData = new Uint8Array([1, 2, 3])
      const secondData = new Uint8Array([4, 5, 6])
      const createSpecialArgs = (data: Uint8Array): SpecialArg[] => [
        new SpecialArg({
          key: "df",
          arrowDataframe: { data: { data } },
        }),
      ]
      const componentRegistry = getComponentRegistry()
      const widgetMgr = new WidgetStateManager({
        sendRerunBackMsg: vi.fn(),
        formsDataChanged: vi.fn(),
      })
      const { rerender } = renderWithContexts(
        <ComponentInstance
          element={createElementProp({ bar: 5 }, createSpecialArgs(firstData))}
          disabled={false}
          widgetMgr={widgetMgr}
          componentRegistry={componentRegistry}
        />
      )
      const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
      // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
      const postMessage = vi.spyOn(iframe.contentWindow, "postMessage")
      dispatchIframeMessage(iframe, {
        type: ComponentMessageType.COMPONENT_READY,
      })

      rerender(
        <ComponentInstance
          element={createElementProp(
            { bar: 10 },
            createSpecialArgs(secondData)
          )}
          disabled={false}
          widgetMgr={widgetMgr}
          componentRegistry={componentRegistry}
        />
      )

      const expectedDfs = (data: Uint8Array): unknown[] => [
        expect.objectContaining({
          key: "df",
          value: expect.objectContaining({
            data: expect.objectContaining({ data }),
          }),
        }),
      ]
      expect(postMessage).toHaveBeenCalledTimes(2)
      expect(postMessage).toHaveBeenNthCalledWith(
        1,
        renderMsg({ bar: 5 }, expectedDfs(firstData)),
        "*"
      )
      expect(postMessage).toHaveBeenNthCalledWith(
        2,
        renderMsg({ bar: 10 }, expectedDfs(secondData)),
        "*"
      )
    })
  })

  describe("Error handling", () => {
    it("triggers component registry's checkSourceUrlResponse when component is mounted", () => {
      const componentRegistry = getComponentRegistry()
      const checkSourceUrlResponseSpy = vi.spyOn(
        componentRegistry,
        "checkSourceUrlResponse"
      )
      renderWithContexts(
        <ComponentInstance
          element={createElementProp()}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )

      expect(checkSourceUrlResponseSpy).toHaveBeenCalledWith(
        "http://a.mock.url?streamlitUrl=http%3A%2F%2Flocalhost%3A3000%2F",
        MOCK_COMPONENT_NAME
      )
    })

    it("triggers component registry's sendTimeoutError when component has timed out waiting for READY message", async () => {
      const componentRegistry = getComponentRegistry()
      // spy on Component Registry's sendTimeoutError method
      const sendTimeoutErrorSpy = vi.spyOn(
        componentRegistry,
        "sendTimeoutError"
      )

      renderWithContexts(
        <ComponentInstance
          element={createElementProp()}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )
      // Advance past our warning timeout, and force a re-render.
      await act(() => vi.advanceTimersByTime(COMPONENT_READY_WARNING_TIME_MS))

      expect(sendTimeoutErrorSpy).toHaveBeenCalledWith(
        "http://a.mock.url?streamlitUrl=http%3A%2F%2Flocalhost%3A3000%2F",
        MOCK_COMPONENT_NAME
      )
    })
  })

  describe("SET_COMPONENT_VALUE handler", () => {
    it("handles JSON values", () => {
      const componentRegistry = getComponentRegistry()
      const jsonValue = {
        foo: "string",
        bar: 123,
        list: [1, "foo", false],
      }

      const element = createElementProp(jsonValue)
      renderWithContexts(
        <ComponentInstance
          element={element}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )

      const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
      // SET COMPONENT_READY
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: 1,
            type: ComponentMessageType.COMPONENT_READY,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )
      // SET COMPONENT_VALUE
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: 1,
            type: ComponentMessageType.SET_COMPONENT_VALUE,
            dataType: "json",
            value: jsonValue,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )
      const widgetMgr = vi.mocked(WidgetStateManager).mock.instances[0]
      expect(widgetMgr.setJsonValue).toHaveBeenCalledWith(
        element.id,
        jsonValue,
        { formId: element.formId, fragmentId: undefined, fromUser: true }
      )
    })

    it("handles bytes values", () => {
      const jsonValue = {}

      const element = createElementProp(jsonValue)
      const componentRegistry = getComponentRegistry()
      renderWithContexts(
        <ComponentInstance
          element={element}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          // Also verify that we can pass a fragmentID down to setBytesValue.
          fragmentId="myFragmentId"
          componentRegistry={componentRegistry}
        />
      )

      const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
      // SET COMPONENT_READY
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: 1,
            type: ComponentMessageType.COMPONENT_READY,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )

      const bytesValue = new Uint8Array([0, 1, 2])
      // SET COMPONENT_VALUE
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: 1,
            type: ComponentMessageType.SET_COMPONENT_VALUE,
            dataType: "bytes",
            value: bytesValue,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )
      const widgetMgr = vi.mocked(WidgetStateManager).mock.instances[0]
      expect(widgetMgr.setBytesValue).toHaveBeenCalledWith(
        element.id,
        bytesValue,
        { formId: element.formId, fragmentId: "myFragmentId", fromUser: true }
      )
    })

    //   // TODO: implement test to check handling of daataframe values

    it("warns if called before COMPONENT_READY", () => {
      const jsonValue = {
        foo: "string",
        bar: 123,
        list: [1, "foo", false],
      }

      const element = createElementProp(jsonValue)
      const componentRegistry = getComponentRegistry()
      renderWithContexts(
        <ComponentInstance
          element={element}
          disabled={false}
          widgetMgr={
            new WidgetStateManager({
              sendRerunBackMsg: vi.fn(),
              formsDataChanged: vi.fn(),
            })
          }
          componentRegistry={componentRegistry}
        />
      )
      const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
      // SET COMPONENT_VALUE
      dispatchMessageEvent(
        new MessageEvent("message", {
          data: {
            isStreamlitMessage: true,
            apiVersion: 1,
            type: ComponentMessageType.SET_COMPONENT_VALUE,
            dataType: "bytes",
            value: jsonValue,
          },
          // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
          source: iframe.contentWindow,
        })
      )
      const widgetMgr = vi.mocked(WidgetStateManager).mock.instances[0]
      expect(widgetMgr.setJsonValue).not.toHaveBeenCalled()

      expect(logWarnSpy).toHaveBeenCalledWith(
        `Got ${ComponentMessageType.SET_COMPONENT_VALUE} before ${ComponentMessageType.COMPONENT_READY}!`
      )
    })

    describe("SET_FRAME_HEIGHT handler", () => {
      it("updates the frameHeight without re-rendering", () => {
        const jsonValue = {}
        const element = createElementProp(jsonValue)
        const componentRegistry = getComponentRegistry()
        renderWithContexts(
          <ComponentInstance
            element={element}
            disabled={false}
            widgetMgr={
              new WidgetStateManager({
                sendRerunBackMsg: vi.fn(),
                formsDataChanged: vi.fn(),
              })
            }
            componentRegistry={componentRegistry}
          />
        )
        const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
        // SET COMPONENT_READY
        dispatchMessageEvent(
          new MessageEvent("message", {
            data: {
              isStreamlitMessage: true,
              apiVersion: 1,
              type: ComponentMessageType.COMPONENT_READY,
            },
            // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
            source: iframe.contentWindow,
          })
        )
        // SET IFRAME_HEIGHT
        dispatchMessageEvent(
          new MessageEvent("message", {
            data: {
              isStreamlitMessage: true,
              apiVersion: 1,
              type: ComponentMessageType.SET_FRAME_HEIGHT,
              height: 100,
            },
            // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
            source: iframe.contentWindow,
          })
        )

        // Updating the frameheight intentionally does *not* cause a re-render
        // (instead, it directly updates the iframeRef) - so we can't check
        // that `child.prop("height") == 100`
        expect(iframe).toHaveAttribute("height", "100")
      })

      it("ignores a message without a height and warns", () => {
        const instanceLogWarnSpy = vi
          .spyOn(getLogger("ComponentInstance"), "warn")
          .mockImplementation(() => {})
        renderWithContexts(
          <ComponentInstance
            element={createElementProp({ height: 100 })}
            disabled={false}
            widgetMgr={
              new WidgetStateManager({
                sendRerunBackMsg: vi.fn(),
                formsDataChanged: vi.fn(),
              })
            }
            componentRegistry={getComponentRegistry()}
          />
        )
        const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
        dispatchIframeMessage(iframe, {
          type: ComponentMessageType.COMPONENT_READY,
        })

        expect(instanceLogWarnSpy).not.toHaveBeenCalled()

        dispatchIframeMessage(iframe, {
          type: ComponentMessageType.SET_FRAME_HEIGHT,
        })
        expect(instanceLogWarnSpy).toHaveBeenCalledWith(
          "handleSetFrameHeight: missing 'height' prop"
        )
        expect(iframe).toHaveAttribute("height", "100")

        instanceLogWarnSpy.mockRestore()
      })

      it("warns if called before COMPONENT_READY", () => {
        const jsonValue = {
          foo: "string",
          bar: 123,
          list: [1, "foo", false],
        }

        const element = createElementProp(jsonValue)
        const componentRegistry = getComponentRegistry()
        renderWithContexts(
          <ComponentInstance
            element={element}
            disabled={false}
            widgetMgr={
              new WidgetStateManager({
                sendRerunBackMsg: vi.fn(),
                formsDataChanged: vi.fn(),
              })
            }
            componentRegistry={componentRegistry}
          />
        )
        const iframe = screen.getByTitle(MOCK_COMPONENT_NAME)
        // SET IFRAME_HEIGHT
        dispatchMessageEvent(
          new MessageEvent("message", {
            data: {
              isStreamlitMessage: true,
              apiVersion: 1,
              type: ComponentMessageType.SET_FRAME_HEIGHT,
              height: 100,
            },
            // @ts-expect-error - getByTitle returns HTMLElement, which has no contentWindow
            source: iframe.contentWindow,
          })
        )
        const widgetMgr = vi.mocked(WidgetStateManager).mock.instances[0]
        expect(widgetMgr.setJsonValue).not.toHaveBeenCalled()

        expect(logWarnSpy).toHaveBeenCalledWith(
          `Got ${ComponentMessageType.SET_FRAME_HEIGHT} before ${ComponentMessageType.COMPONENT_READY}!`
        )
      })
    })
  })

  function renderMsg(
    args: Record<string, unknown>,
    dataframes: unknown[],
    disabled = false,
    theme = {
      ...toExportedTheme(mockTheme.emotion),
      // Fills in the deprecated font property for backwards compatibility
      font: mockTheme.emotion.genericFonts.bodyFont,
      base: bgColorToBaseString(mockTheme.emotion.colors.bgColor),
    }
  ): Record<string, unknown> {
    return forwardMsg(StreamlitMessageType.RENDER, {
      args,
      dfs: dataframes,
      disabled,
      theme,
    })
  }

  function forwardMsg(
    type: StreamlitMessageType,
    data: Record<string, unknown>
  ): Record<string, unknown> {
    return { type, ...data }
  }

  /** Create a ComponentInstance.props.element prop with the given args. */
  function createElementProp(
    jsonArgs: Record<string, unknown> = {},
    specialArgs: SpecialArg[] = [],
    overrides: Partial<ComponentInstanceProto.$Properties> = {}
  ): ComponentInstanceProto {
    return ComponentInstanceProto.create({
      jsonArgs: JSON.stringify(jsonArgs),
      specialArgs,
      componentName: MOCK_COMPONENT_NAME,
      id: MOCK_WIDGET_ID,
      url: MOCK_COMPONENT_URL,
      ...overrides,
    })
  }
})
