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
import { Float64, Table, tableToIPC, vectorFromArray } from "apache-arrow"
import type { View as VegaView, Spec as VgSpec } from "vega"
import embed, { type VisualizationSpec } from "vega-embed"
import { expressionInterpreter } from "vega-interpreter"
import type { Mock, Mocked } from "vitest"

import { useFormClearHelper } from "~lib/components/widgets/Form/FormClearHelper"
import { Quiver } from "~lib/dataframes/Quiver"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

import {
  getDataArray,
  getDataArrays,
  getInlineData,
  type VegaLiteChartElement,
  type WrappedNamedDataset,
} from "./arrowUtils"
import { useVegaEmbed } from "./useVegaEmbed"
import { useVegaLiteSelections } from "./useVegaLiteSelections"

// Mock the "vega-embed" library:
vi.mock("vega-embed", () => ({
  __esModule: true,
  default: vi.fn(),
}))

// Mock "useVegaLiteSelections" so we can observe calls:
vi.mock("./useVegaLiteSelections", () => ({
  __esModule: true,
  useVegaLiteSelections: vi.fn(),
}))

// Mock "useFormClearHelper" to ensure it is called:
vi.mock("~lib/components/widgets/Form/FormClearHelper", () => ({
  __esModule: true,
  useFormClearHelper: vi.fn(),
}))

// Utility mock for getDataArrays / getInlineData from arrowUtils:
vi.mock("./arrowUtils", async () => {
  // We'll only re-implement the named functions used in code.
  const actual = await vi.importActual<object>("./arrowUtils")
  return {
    __esModule: true,
    ...actual,
    getDataArrays: vi.fn(),
    getInlineData: vi.fn(),
    getDataArray: vi.fn(),
  }
})

/**
 * A one-row Quiver stand-in. Two stand-ins have the same bytes when their
 * `content` matches.
 */
const fakeQuiver = (content: string): Quiver =>
  ({
    content,
    dimensions: { numDataRows: 1 },
    hasSameBytes: (other: Quiver) =>
      (other as unknown as { content: string }).content === content,
  }) as unknown as Quiver

/** Arrow IPC bytes of a one-column float64 table. */
const floatBytes = (values: number[]): Uint8Array =>
  tableToIPC(
    new Table({ y: vectorFromArray(values, new Float64()) }),
    "stream"
  )

// We don't necessarily need to mock all `WidgetStateManager` methods, but let's do so:
const createMockWidgetMgr = (): Mocked<WidgetStateManager> =>
  ({
    getElementState: vi.fn(),
    setElementState: vi.fn(),
    getStringValue: vi.fn(),
    setStringValue: vi.fn(),
  }) as unknown as Mocked<WidgetStateManager>

// ------------------------------------------
// 2. The Tests
// ------------------------------------------

describe("useVegaEmbed hook", () => {
  let mockWidgetMgr: Mocked<WidgetStateManager>
  let mockVegaView: Mocked<VegaView>
  let mockEmbedReturn: {
    vgSpec: Record<string, unknown>
    view: Mocked<VegaView>
    finalize: () => void
  }

  beforeEach(() => {
    vi.resetAllMocks()

    mockWidgetMgr = createMockWidgetMgr()
    mockVegaView = {
      insert: vi.fn().mockReturnThis(),
      resize: vi.fn().mockReturnThis(),
      runAsync: vi.fn().mockResolvedValue(null),
      setState: vi.fn().mockReturnThis(),
      data: vi.fn().mockReturnThis(),
      remove: vi.fn().mockReturnThis(),
      width: vi.fn().mockReturnThis(),
      height: vi.fn().mockReturnThis(),
      toImageURL: vi.fn().mockResolvedValue("data:image/png;base64,mock"),
    } as unknown as Mocked<VegaView>

    // vega-embed returns { vgSpec, view, finalize }
    mockEmbedReturn = {
      vgSpec: { data: [{}] },
      view: mockVegaView,
      finalize: vi.fn(),
    }

    // By default, embed(...) resolves to our mockEmbedReturn
    ;(embed as unknown as Mock).mockResolvedValue(mockEmbedReturn)

    // Mock useVegaLiteSelections returns its lifecycle callbacks:
    ;(useVegaLiteSelections as Mock).mockReturnValue({
      maybeConfigureSelections: vi
        .fn()
        .mockImplementation((view: VegaView) => view),
      teardownSelections: vi.fn(),
      onFormCleared: vi.fn(),
      endSelectionRestore: vi.fn(),
    })

    // Default stubs:
    ;(useFormClearHelper as Mock).mockImplementation(() => {})
    ;(getDataArrays as Mock).mockReturnValue({})
    ;(getInlineData as Mock).mockReturnValue(null)
    ;(getDataArray as Mock).mockReturnValue([])
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it("creates a new Vega view via embed, finalizes existing view, inserts data, and returns a VegaView", async () => {
    const containerRef = { current: null }
    const chartElement: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    // mount hook
    const { result } = renderHook(() =>
      useVegaEmbed(chartElement, mockWidgetMgr)
    )

    // Create a mock div to pass as containerRef
    const div = document.createElement("div")
    // @ts-expect-error We simulate a ref j
    containerRef.current = div

    // Act: call createView
    let returnedView: VegaView | null = null
    await act(async () => {
      returnedView = await result.current.createView(containerRef, {})
    })

    // 1) Existing view is finalized (nothing yet, so finalize no-op):
    expect(mockEmbedReturn.finalize).not.toHaveBeenCalled()

    // 2) embed(...) is called with containerRef.current and spec
    expect(embed).toHaveBeenCalledWith(
      div,
      {},
      {
        ast: true,
        expr: expressionInterpreter,
        tooltip: { disableDefaultStyle: true },
        defaultStyle: false,
        actions: false,
        patch: expect.any(Function),
      }
    )

    // 3) the returned vegaView is stored
    expect(returnedView).toBe(mockVegaView)

    // 4) maybeConfigureSelections is called
    const useVegaLiteSelectionsMock = (useVegaLiteSelections as Mock).mock

    const { maybeConfigureSelections } =
      useVegaLiteSelectionsMock.results[0].value
    expect(maybeConfigureSelections).toHaveBeenCalledWith(mockVegaView)

    // 5) Insert data (getInlineData => null, so none inserted)
    expect(mockVegaView.insert).not.toHaveBeenCalled() // if getInlineData was null
    expect(mockVegaView.runAsync).toHaveBeenCalled() // runAsync

    // 6) Resizes the new vega view
    expect(mockVegaView.resize).toHaveBeenCalled()
    expect(mockVegaView.runAsync).toHaveBeenCalled()
  })

  it("ends selection restore after the initial resize pulse", async () => {
    const chartElement: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: ["brush"],
      formId: "",
    }

    const { result } = renderHook(() =>
      useVegaEmbed(chartElement, mockWidgetMgr)
    )
    const containerRef = { current: document.createElement("div") }

    await act(async () => {
      await result.current.createView(containerRef, {})
    })

    const { maybeConfigureSelections, endSelectionRestore } = (
      useVegaLiteSelections as Mock
    ).mock.results[0].value as {
      maybeConfigureSelections: Mock
      endSelectionRestore: Mock
    }

    expect(maybeConfigureSelections).toHaveBeenCalledWith(mockVegaView)
    expect(endSelectionRestore).toHaveBeenCalled()
    expect(mockVegaView.resize).toHaveBeenCalled()
    expect(endSelectionRestore.mock.invocationCallOrder[0]).toBeGreaterThan(
      mockVegaView.resize.mock.invocationCallOrder[0]
    )
  })

  it("finalizes old view if one exists before creating a new one", async () => {
    const containerRef = { current: null }
    const chartElement: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    // mount hook
    const { result } = renderHook(() =>
      useVegaEmbed(chartElement, mockWidgetMgr)
    )

    // Suppose we have an existing view in place, so let's do a first call:
    // We ensure finalize is set on the first creation
    {
      const div = document.createElement("div")
      // @ts-expect-error We want the ref to be set correctly
      containerRef.current = div

      await act(async () => {
        await result.current.createView(containerRef, {})
      })
    }
    // Now, embed.finalize hasn't been called yet because we just created it once
    expect(mockEmbedReturn.finalize).not.toHaveBeenCalled()

    // Now we do a second call to createView => it should finalize old view
    const secondDiv = document.createElement("div")
    // @ts-expect-error We want the ref to be set correctly
    containerRef.current = secondDiv

    await act(async () => {
      await result.current.createView(containerRef, {})
    })

    // The old finalize method is now called
    expect(mockEmbedReturn.finalize).toHaveBeenCalledTimes(1)
    const { teardownSelections } = (useVegaLiteSelections as Mock).mock
      .results[0].value
    expect(teardownSelections).toHaveBeenCalledTimes(1)
  })

  it("throws an error if containerRef is missing", async () => {
    const chartElement: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    const { result } = renderHook(() =>
      useVegaEmbed(chartElement, mockWidgetMgr)
    )

    await expect(
      result.current.createView({ current: null }, {})
    ).rejects.toThrow("Element missing.")

    expect(embed).not.toHaveBeenCalled()
  })

  it("finalizeView finalizes and clears references", async () => {
    const chartElement: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }
    const { result } = renderHook(() =>
      useVegaEmbed(chartElement, mockWidgetMgr)
    )

    const containerRef = { current: null }
    // @ts-expect-error We want the ref to be set correctly
    containerRef.current = document.createElement("div")

    // createView => embed => sets vegaFinalizer
    await act(async () => {
      await result.current.createView(containerRef, {})
    })

    // The finalize function is provided by vega-embed
    // eslint-disable-next-line @typescript-eslint/require-await
    await act(async () => {
      result.current.finalizeView()
    })
    const { teardownSelections } = (useVegaLiteSelections as Mock).mock
      .results[0].value
    expect(teardownSelections).toHaveBeenCalledOnce()
    expect(mockEmbedReturn.finalize).toHaveBeenCalled()
    expect(teardownSelections.mock.invocationCallOrder[0]).toBeLessThan(
      (mockEmbedReturn.finalize as Mock).mock.invocationCallOrder[0]
    )

    // The stored references are cleared (not easily tested directly,
    // but if we tried to re-finalize, finalize shouldn't be called again):
    // eslint-disable-next-line @typescript-eslint/require-await
    await act(async () => {
      result.current.finalizeView()
    })
    // finalize is not called a second time
    expect(mockEmbedReturn.finalize).toHaveBeenCalledTimes(1)
    expect(teardownSelections).toHaveBeenCalledTimes(1)
  })

  it("finalizes and clears the view when selection teardown throws", async () => {
    const chartElement: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: ["selection"],
      formId: "",
    }
    const { result } = renderHook(() =>
      useVegaEmbed(chartElement, mockWidgetMgr)
    )
    const containerRef = { current: document.createElement("div") }

    await act(async () => {
      await result.current.createView(containerRef, {})
    })
    const { teardownSelections } = (useVegaLiteSelections as Mock).mock
      .results[0].value
    teardownSelections.mockImplementationOnce(() => {
      throw new Error("selection teardown failed")
    })

    expect(() => result.current.finalizeView()).toThrow(
      "selection teardown failed"
    )
    expect(mockEmbedReturn.finalize).toHaveBeenCalledOnce()

    expect(() => result.current.finalizeView()).not.toThrow()
    expect(mockEmbedReturn.finalize).toHaveBeenCalledOnce()
  })

  it("updateView returns null if no vegaView is present", async () => {
    const chartElement: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }
    const { result } = renderHook(() =>
      useVegaEmbed(chartElement, mockWidgetMgr)
    )

    let updatedView: VegaView | null = null
    await act(async () => {
      updatedView = await result.current.updateView(null, [])
    })
    expect(updatedView).toBeNull()
  })

  it("updateView updates data and datasets, then runs async", async () => {
    const chartElement: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    const { result } = renderHook(() =>
      useVegaEmbed(chartElement, mockWidgetMgr)
    )

    const containerRef = { current: null }
    // @ts-expect-error We want the ref to be set correctly
    containerRef.current = document.createElement("div")

    // createView => ensures vegaView isn't null
    await act(async () => {
      await result.current.createView(containerRef, {})
    })

    const quiverData = {
      data: { numRows: 5, numCols: 2 },
      dimensions: { dataRows: 5, dataCols: 2 },
      isEmpty: () => false,
      columnTypes: { index: ["int"], data: ["int"] },
    } as unknown as Quiver

    await act(async () => {
      await result.current.updateView(quiverData, [])
    })

    // We can verify that it tried to update data sets in the vegaView
    // Because `updateData` calls `view.data` or `view.insert`
    expect(mockVegaView.insert).toHaveBeenCalledTimes(1)
    // 2 from createView, 1 from updateView -> .resize().runAsync()
    expect(mockVegaView.runAsync).toHaveBeenCalledTimes(3)
  })

  it("uses latest props data/datasets on createView after rerender", async () => {
    const initialElement: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [
        {
          name: "old",
          hasName: true,
          data: { dimensions: { numDataRows: 1 } } as Quiver,
        },
      ],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    const { result, rerender } = renderHook(
      ({ element }) => useVegaEmbed(element, mockWidgetMgr),
      { initialProps: { element: initialElement } }
    )

    const updatedDatasets = [
      { name: "new", hasName: true, data: { dimensions: { numDataRows: 1 } } },
    ] as unknown
    const updatedElement = {
      ...initialElement,
      datasets: updatedDatasets,
    } as VegaLiteChartElement
    ;(getInlineData as Mock).mockReturnValue(null)
    ;(getDataArrays as Mock).mockReturnValue({ new: [{ x: 1 }] })

    rerender({ element: updatedElement })

    const containerRef = { current: document.createElement("div") }

    await act(async () => {
      await result.current.createView(containerRef, {})
    })

    // getDataArrays should have been called with the latest datasets
    const lastCallArg = (getDataArrays as Mock).mock.calls.at(-1)?.[0]
    expect(lastCallArg).toBe(updatedDatasets)
    // Named rows are merged into the embed spec so Vega-Lite can compile them.
    expect(embed).toHaveBeenCalledWith(
      containerRef.current,
      expect.objectContaining({ datasets: { new: [{ x: 1 }] } }),
      expect.anything()
    )
    expect(mockVegaView.insert).not.toHaveBeenCalledWith("new", [{ x: 1 }])
  })

  it("uses single dataset name as default for inline data insert", async () => {
    const element: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))

    const inline = [{ d: "inline" }]
    ;(getInlineData as Mock).mockReturnValue(inline)
    ;(getDataArrays as Mock).mockReturnValue({ only: [{ d: "ds" }] })

    const containerRef = { current: document.createElement("div") }
    await act(async () => {
      await result.current.createView(containerRef, {})
    })

    // Named rows go to the embed spec; insert is only the unnamed inline data.
    expect(embed).toHaveBeenCalledWith(
      containerRef.current,
      expect.objectContaining({ datasets: { only: [{ d: "ds" }] } }),
      expect.anything()
    )
    expect(mockVegaView.insert).toHaveBeenCalledTimes(1)
    expect(mockVegaView.insert).toHaveBeenCalledWith("only", inline)
  })

  it("merges named arrow datasets into existing spec.datasets before embed", async () => {
    const element: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))

    const featureCollection = {
      type: "FeatureCollection",
      features: [],
    }
    const spec = { datasets: { geo: featureCollection } }
    ;(getInlineData as Mock).mockReturnValue(null)
    ;(getDataArrays as Mock).mockReturnValue({
      lookup: [{ id: 1, population: 10 }],
    })

    const containerRef = { current: document.createElement("div") }
    await act(async () => {
      await result.current.createView(
        containerRef,
        spec as unknown as VisualizationSpec
      )
    })

    expect(embed).toHaveBeenCalledWith(
      containerRef.current,
      expect.objectContaining({
        datasets: {
          geo: featureCollection,
          lookup: [{ id: 1, population: 10 }],
        },
      }),
      expect.anything()
    )
    expect(spec.datasets).toEqual({ geo: featureCollection })
    expect(mockVegaView.insert).not.toHaveBeenCalled()
  })

  it("passes string specs to embed without parsing them as JSON", async () => {
    const element: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))
    ;(getInlineData as Mock).mockReturnValue(null)
    ;(getDataArrays as Mock).mockReturnValue({ lookup: [{ id: 1 }] })

    const containerRef = { current: document.createElement("div") }
    const specUrl = "https://example.invalid/spec.json"
    await act(async () => {
      await result.current.createView(containerRef, specUrl)
    })

    expect(embed).toHaveBeenCalledWith(
      containerRef.current,
      specUrl,
      expect.anything()
    )
    expect(mockVegaView.insert).toHaveBeenCalledWith("lookup", [{ id: 1 }])
  })

  it.each([
    ["keeps its name", "lookup"],
    // Altair renames a dataset whenever its data changes.
    ["is renamed", "lookup_2"],
  ])(
    "replays a dataset that changes and %s while embed is pending",
    async (_description, newName) => {
      let resolveEmbed!: (value: typeof mockEmbedReturn) => void
      ;(embed as unknown as Mock).mockImplementation(
        () =>
          new Promise(resolve => {
            resolveEmbed = resolve
          })
      )

      const oldDatasets = [
        {
          name: "lookup",
          hasName: true,
          data: fakeQuiver("old"),
        },
      ] as WrappedNamedDataset[]
      const newDatasets = [
        {
          name: newName,
          hasName: true,
          data: fakeQuiver("new"),
        },
      ] as WrappedNamedDataset[]

      const initialElement: VegaLiteChartElement = {
        id: "chartId",
        data: null,
        datasets: oldDatasets,
        spec: "",
        useContainerWidth: false,
        vegaLiteTheme: "",
        selectionMode: [],
        formId: "",
      }

      const { result, rerender } = renderHook(
        ({ element }) => useVegaEmbed(element, mockWidgetMgr),
        { initialProps: { element: initialElement } }
      )

      ;(getInlineData as Mock).mockReturnValue(null)
      ;(getDataArrays as Mock).mockReturnValue({ lookup: [{ id: 1 }] })
      ;(getDataArray as Mock).mockReturnValue([{ id: 2 }])

      const containerRef = { current: document.createElement("div") }
      let createPromise!: Promise<VegaView | null>
      act(() => {
        createPromise = result.current.createView(containerRef, {})
      })

      rerender({
        element: { ...initialElement, datasets: newDatasets },
      })

      await act(async () => {
        const skipped = await result.current.updateView(null, newDatasets)
        expect(skipped).toBeNull()
      })

      await act(async () => {
        resolveEmbed(mockEmbedReturn)
        await createPromise
      })

      // The replay writes to the name compiled into the view.
      expect(mockVegaView.data).toHaveBeenCalledWith("lookup", [{ id: 2 }])
      expect(mockVegaView.insert).not.toHaveBeenCalled()
    }
  )

  it("replays a second named-dataset update that arrives during deferred runAsync", async () => {
    let resolveEmbed!: (value: typeof mockEmbedReturn) => void
    ;(embed as unknown as Mock).mockImplementation(
      () =>
        new Promise(resolve => {
          resolveEmbed = resolve
        })
    )

    let runAsyncCalls = 0
    let resolveReplayRun!: () => void
    let thirdRunStarted!: () => void
    const thirdRunStartedPromise = new Promise<void>(resolve => {
      thirdRunStarted = resolve
    })
    mockVegaView.runAsync.mockImplementation(() => {
      runAsyncCalls += 1
      if (runAsyncCalls === 3) {
        thirdRunStarted()
        return new Promise<VegaView>(resolve => {
          resolveReplayRun = () => {
            resolve(mockVegaView)
          }
        })
      }
      return Promise.resolve(mockVegaView)
    })

    const datasetsA = [
      {
        name: "lookup",
        hasName: true,
        data: fakeQuiver("a"),
      },
    ] as WrappedNamedDataset[]
    const datasetsB = [
      {
        name: "lookup",
        hasName: true,
        data: fakeQuiver("b"),
      },
    ] as WrappedNamedDataset[]
    const datasetsC = [
      {
        name: "lookup",
        hasName: true,
        data: fakeQuiver("c"),
      },
    ] as WrappedNamedDataset[]

    const initialElement: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: datasetsA,
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    const { result, rerender } = renderHook(
      ({ element }) => useVegaEmbed(element, mockWidgetMgr),
      { initialProps: { element: initialElement } }
    )

    ;(getInlineData as Mock).mockReturnValue(null)
    ;(getDataArrays as Mock).mockReturnValue({ lookup: [{ id: 1 }] })
    ;(getDataArray as Mock).mockImplementation(
      (quiver: { content?: string }) => [{ id: quiver.content }]
    )

    const containerRef = { current: document.createElement("div") }
    let createPromise!: Promise<VegaView | null>
    act(() => {
      createPromise = result.current.createView(containerRef, {})
    })

    rerender({
      element: { ...initialElement, datasets: datasetsB },
    })

    await act(async () => {
      const skipped = await result.current.updateView(null, datasetsB)
      expect(skipped).toBeNull()
    })

    await act(async () => {
      resolveEmbed(mockEmbedReturn)
      await thirdRunStartedPromise
    })

    rerender({
      element: { ...initialElement, datasets: datasetsC },
    })

    await act(async () => {
      const skipped = await result.current.updateView(null, datasetsC)
      expect(skipped).toBeNull()
    })

    await act(async () => {
      resolveReplayRun()
      await createPromise
    })

    expect(mockVegaView.data).toHaveBeenCalledWith("lookup", [{ id: "b" }])
    expect(mockVegaView.data).toHaveBeenCalledWith("lookup", [{ id: "c" }])
  })

  it("discards a superseded createView when the older embed resolves last", async () => {
    const embedResolvers: ((value: typeof mockEmbedReturn) => void)[] = []
    ;(embed as unknown as Mock).mockImplementation(
      () =>
        new Promise(resolve => {
          embedResolvers.push(resolve)
        })
    )

    const makeView = (): Mocked<VegaView> =>
      ({
        insert: vi.fn().mockReturnThis(),
        resize: vi.fn().mockReturnThis(),
        runAsync: vi.fn().mockResolvedValue(null),
        data: vi.fn().mockReturnThis(),
        remove: vi.fn().mockReturnThis(),
        width: vi.fn().mockReturnThis(),
        height: vi.fn().mockReturnThis(),
      }) as unknown as Mocked<VegaView>

    const firstView = makeView()
    const secondView = makeView()
    const firstFinalize = vi.fn()
    const secondFinalize = vi.fn()

    const datasetsA = [
      {
        name: "lookup",
        hasName: true,
        data: fakeQuiver("a"),
      },
    ] as WrappedNamedDataset[]
    const datasetsB = [
      {
        name: "lookup",
        hasName: true,
        data: fakeQuiver("b"),
      },
    ] as WrappedNamedDataset[]

    const initialElement: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: datasetsA,
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    const { result, rerender } = renderHook(
      ({ element }) => useVegaEmbed(element, mockWidgetMgr),
      { initialProps: { element: initialElement } }
    )

    ;(getInlineData as Mock).mockReturnValue(null)
    ;(getDataArrays as Mock).mockReturnValue({ lookup: [{ id: 1 }] })
    ;(getDataArray as Mock).mockImplementation(
      (quiver: { content?: string }) => [{ id: quiver.content }]
    )

    const containerRef = { current: document.createElement("div") }
    let firstPromise!: Promise<VegaView | null>
    act(() => {
      firstPromise = result.current.createView(containerRef, {})
    })

    rerender({
      element: { ...initialElement, datasets: datasetsB },
    })

    let secondPromise!: Promise<VegaView | null>
    act(() => {
      secondPromise = result.current.createView(containerRef, {})
    })

    await act(async () => {
      embedResolvers[1]({
        vgSpec: { data: [{}] },
        view: secondView,
        finalize: secondFinalize,
      })
      await secondPromise
    })

    const { endSelectionRestore } = (useVegaLiteSelections as Mock).mock
      .results[0].value as { endSelectionRestore: Mock }
    const restoreCallsAfterSecond = endSelectionRestore.mock.calls.length
    expect(restoreCallsAfterSecond).toBeGreaterThan(0)

    await act(async () => {
      embedResolvers[0]({
        vgSpec: { data: [{}] },
        view: firstView,
        finalize: firstFinalize,
      })
      expect(await firstPromise).toBeNull()
    })

    expect(firstFinalize).toHaveBeenCalled()
    expect(firstView.data).not.toHaveBeenCalled()
    expect(firstView.insert).not.toHaveBeenCalled()
    expect(secondView.data).not.toHaveBeenCalled()
    expect(secondView.runAsync).toHaveBeenCalled()
    expect(endSelectionRestore).toHaveBeenCalledTimes(restoreCallsAfterSecond)

    await act(async () => {
      const updated = await result.current.updateView(null, datasetsB)
      expect(updated).toBe(secondView)
    })
  })

  it("uses 'source' as default dataset name when no datasets but vgSpec.data present", async () => {
    const element: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))

    const inline = [{ d: "inline" }]
    ;(getInlineData as Mock).mockReturnValue(inline)
    ;(getDataArrays as Mock).mockReturnValue(null)

    const containerRef = { current: document.createElement("div") }
    await act(async () => {
      await result.current.createView(containerRef, {})
    })

    // Inline insert should target the default 'source' dataset
    expect(mockVegaView.insert).toHaveBeenCalledWith("source", inline)
  })

  describe("embed patch", () => {
    const inline = [{ d: "inline" }]

    /**
     * Creates a view whose mocked embed applies the `patch` option to
     * `compiledSpec`, as vega-embed does after the Vega-Lite compile, and
     * returns the patched spec.
     */
    const createPatchedView = async (
      compiledSpec: VgSpec,
      namedDatasets: Record<string, unknown[]> | null = null
    ): Promise<VgSpec | undefined> => {
      let patchedSpec: VgSpec | undefined
      ;(embed as unknown as Mock).mockImplementation(
        (_el, _spec, opts: { patch?: (spec: VgSpec) => VgSpec }) => {
          patchedSpec = opts.patch?.(compiledSpec)
          return Promise.resolve({
            ...mockEmbedReturn,
            vgSpec: patchedSpec ?? compiledSpec,
          })
        }
      )
      ;(getInlineData as Mock).mockReturnValue(inline)
      ;(getDataArrays as Mock).mockReturnValue(namedDatasets)

      const element: VegaLiteChartElement = {
        id: "chartId",
        data: null,
        datasets: [],
        spec: "",
        useContainerWidth: false,
        vegaLiteTheme: "",
        selectionMode: [],
        formId: "",
      }
      const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))
      await act(async () => {
        await result.current.createView(
          { current: document.createElement("div") },
          {}
        )
      })
      return patchedSpec
    }

    it.each([
      [
        "the default source dataset",
        { data: [{ name: "source" }] },
        null,
        [{ name: "source", values: inline }],
      ],
      [
        "the single named dataset",
        { data: [{ name: "only", values: [{ d: "ds" }] }] },
        { only: [{ d: "ds" }] },
        [{ name: "only", values: [{ d: "ds" }, ...inline] }],
      ],
    ])(
      "writes unnamed rows into %s before the first run",
      async (_description, compiledSpec, namedDatasets, expectedData) => {
        const patchedSpec = await createPatchedView(
          compiledSpec,
          namedDatasets
        )

        expect(patchedSpec?.data).toEqual(expectedData)
        expect(mockVegaView.insert).not.toHaveBeenCalled()
      }
    )

    it.each([
      ["has no such dataset", { name: "other" }],
      ["loads a URL", { name: "source", url: "data.csv" }],
      ["derives from another dataset", { name: "source", source: "other" }],
      [
        "parses a format",
        { name: "source", values: [], format: { parse: { d: "date" } } },
      ],
      [
        "holds non-array values",
        {
          name: "source",
          values: { type: "FeatureCollection", features: [] },
        },
      ],
    ])(
      "inserts unnamed rows after embed when the compiled spec %s",
      async (_description, dataEntry) => {
        const patchedSpec = await createPatchedView({ data: [dataEntry] })

        expect(patchedSpec?.data).toEqual([dataEntry])
        expect(mockVegaView.insert).toHaveBeenCalledExactlyOnceWith(
          "source",
          inline
        )
      }
    )

    it("prunes domain fields that can't change the domain", async () => {
      const patchedSpec = await createPatchedView({
        data: [
          { name: "source" },
          {
            name: "valid",
            source: "source",
            transform: [
              {
                type: "filter",
                expr: 'isValid(datum["x"]) && isFinite(+datum["x"])',
              },
            ],
          },
          {
            name: "hovered",
            source: "valid",
            transform: [{ type: "filter", expr: "hover" }],
          },
        ],
        scales: [
          {
            name: "x",
            domain: {
              fields: [
                { data: "valid", field: "x" },
                { data: "hovered", field: "x" },
              ],
            },
          },
        ],
      })

      expect(patchedSpec?.scales?.[0].domain).toEqual({
        fields: [{ data: "valid", field: "x" }],
      })
    })
  })

  it("updateView removes stale named datasets not present in new input", async () => {
    const element: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }

    const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))

    const containerRef = { current: document.createElement("div") }
    await act(async () => {
      await result.current.createView(containerRef, {})
    })

    const dsOld = {
      name: "old",
      hasName: true,
      data: fakeQuiver("X"),
    } as WrappedNamedDataset
    ;(getDataArray as Mock).mockReturnValue([{ row: 1 }])

    // First update with 'old' dataset present
    await act(async () => {
      await result.current.updateView(null, [dsOld])
    })

    // Next update with no datasets; 'old' should be removed
    await act(async () => {
      await result.current.updateView(null, [])
    })

    expect(mockVegaView.remove).toHaveBeenCalledWith(
      "old",
      expect.any(Function)
    )
  })

  it("resets zoom and pan when new data is swapped in", async () => {
    const bytes = floatBytes([1, 2, 3])
    const element: VegaLiteChartElement = {
      id: "chartId",
      data: new Quiver({ data: bytes }),
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: ["picked_range"],
      formId: "",
    }
    const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))
    const containerRef = { current: document.createElement("div") }
    await act(async () => {
      await result.current.createView(containerRef, {
        params: [
          { name: "zoom", select: "interval", bind: "scales" },
          // Selections that Streamlit reports keep their store.
          { name: "picked_range", select: "interval", bind: "scales" },
          { name: "brush", select: "interval" },
        ],
        layer: [
          {
            params: [
              { name: "layer_zoom", select: "interval", bind: "scales" },
            ],
            mark: "line",
          },
        ],
      })
    })
    const update = async (data: Quiver): Promise<void> => {
      await act(async () => {
        await result.current.updateView(data, [])
      })
    }

    // A rerun with the same data keeps the zoom.
    await update(new Quiver({ data: bytes.slice() }))
    expect(mockVegaView.remove).not.toHaveBeenCalled()

    await update(new Quiver({ data: floatBytes([4, 5, 6]) }))
    const removedStores = mockVegaView.remove.mock.calls.map(([name]) => name)
    expect(removedStores).toEqual(["zoom_store", "layer_zoom_store"])
  })

  it("swaps data into the view only when its bytes change", async () => {
    const element: VegaLiteChartElement = {
      id: "chartId",
      data: new Quiver({ data: floatBytes([1, 2, 3]) }),
      datasets: [],
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }
    const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))
    const containerRef = { current: document.createElement("div") }
    await act(async () => {
      await result.current.createView(containerRef, {})
    })
    const update = async (data: Quiver | null): Promise<void> => {
      await act(async () => {
        await result.current.updateView(data, [])
      })
    }

    // New values with the same shape and byte size replace the rows.
    const newValues = floatBytes([1, 2, 4])
    await update(new Quiver({ data: newValues }))
    expect(mockVegaView.data).toHaveBeenCalledTimes(1)
    expect(mockVegaView.data).toHaveBeenCalledWith("source", [])

    // A rerun that sends the same bytes again leaves the view alone.
    await update(new Quiver({ data: newValues.slice() }))
    expect(mockVegaView.data).toHaveBeenCalledTimes(1)

    // Empty data removes the rows, and the next data is inserted.
    await update(null)
    expect(mockVegaView.remove).toHaveBeenCalledWith(
      "source",
      expect.any(Function)
    )
    await update(new Quiver({ data: floatBytes([5, 6, 7]) }))
    expect(mockVegaView.insert).toHaveBeenCalledWith("source", [])
    expect(mockVegaView.data).toHaveBeenCalledTimes(1)
  })

  it("swaps renamed datasets into the names the view was created with", async () => {
    // Altair names each dataset by a hash of its contents, so new data
    // renames the datasets while the view keeps its original names.
    const datasets = (
      lineName: string,
      line: string,
      pointsName: string,
      points: string
    ): WrappedNamedDataset[] => [
      { name: lineName, hasName: true, data: fakeQuiver(line) },
      { name: pointsName, hasName: true, data: fakeQuiver(points) },
    ]
    const element: VegaLiteChartElement = {
      id: "chartId",
      data: null,
      datasets: datasets("line_1", "a", "points_1", "p"),
      spec: "",
      useContainerWidth: false,
      vegaLiteTheme: "",
      selectionMode: [],
      formId: "",
    }
    const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))
    const containerRef = { current: document.createElement("div") }
    await act(async () => {
      await result.current.createView(containerRef, {})
    })
    ;(getDataArray as Mock).mockImplementation(
      (quiver: { content?: string }) => [{ id: quiver.content }]
    )

    await act(async () => {
      await result.current.updateView(
        null,
        datasets("line_2", "b", "points_2", "p")
      )
    })
    await act(async () => {
      await result.current.updateView(
        null,
        datasets("line_3", "c", "points_3", "p")
      )
    })

    // Only the changed dataset is swapped, both times into its view name.
    expect(mockVegaView.data).toHaveBeenCalledTimes(2)
    expect(mockVegaView.data).toHaveBeenNthCalledWith(1, "line_1", [
      { id: "b" },
    ])
    expect(mockVegaView.data).toHaveBeenNthCalledWith(2, "line_1", [
      { id: "c" },
    ])
    expect(mockVegaView.insert).not.toHaveBeenCalled()
    expect(mockVegaView.remove).not.toHaveBeenCalled()
  })

  describe("resizeView", () => {
    it("returns false when view is not ready", async () => {
      const element: VegaLiteChartElement = {
        id: "chartId",
        data: null,
        datasets: [],
        spec: "",
        useContainerWidth: false,
        vegaLiteTheme: "",
        selectionMode: [],
        formId: "",
      }

      const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))

      // View hasn't been created yet
      const resizeResult = await result.current.resizeView(800, 600)
      expect(resizeResult).toBe(false)
    })

    it("calls view.width(), view.height(), and view.resize().runAsync() on resize", async () => {
      const element: VegaLiteChartElement = {
        id: "chartId",
        data: null,
        datasets: [],
        spec: "",
        useContainerWidth: false,
        vegaLiteTheme: "",
        selectionMode: [],
        formId: "",
      }

      const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))

      const containerRef = { current: document.createElement("div") }
      await act(async () => {
        await result.current.createView(containerRef, {})
      })

      // Clear mocks after createView to ensure we only assert resizeView calls
      mockVegaView.width.mockClear()
      mockVegaView.height.mockClear()
      mockVegaView.resize.mockClear()
      mockVegaView.runAsync.mockClear()

      // Now resize
      let resizeResult: boolean = false
      await act(async () => {
        resizeResult = await result.current.resizeView(800, 600)
      })

      expect(resizeResult).toBe(true)
      expect(mockVegaView.width).toHaveBeenCalledWith(800)
      expect(mockVegaView.height).toHaveBeenCalledWith(600)
      expect(mockVegaView.resize).toHaveBeenCalled()
    })

    it("skips width/height calls for non-positive values", async () => {
      const element: VegaLiteChartElement = {
        id: "chartId",
        data: null,
        datasets: [],
        spec: "",
        useContainerWidth: false,
        vegaLiteTheme: "",
        selectionMode: [],
        formId: "",
      }

      const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))

      const containerRef = { current: document.createElement("div") }
      await act(async () => {
        await result.current.createView(containerRef, {})
      })

      // Reset mocks
      mockVegaView.width.mockClear()
      mockVegaView.height.mockClear()

      // Resize with 0 values - should skip width/height calls
      await act(async () => {
        await result.current.resizeView(0, 0)
      })

      expect(mockVegaView.width).not.toHaveBeenCalled()
      expect(mockVegaView.height).not.toHaveBeenCalled()
      expect(mockVegaView.resize).toHaveBeenCalled()
    })

    it("returns false and logs warning when resize throws an error", async () => {
      const element: VegaLiteChartElement = {
        id: "chartId",
        data: null,
        datasets: [],
        spec: "",
        useContainerWidth: false,
        vegaLiteTheme: "",
        selectionMode: [],
        formId: "",
      }

      const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))

      const containerRef = { current: document.createElement("div") }
      await act(async () => {
        await result.current.createView(containerRef, {})
      })

      // Clear mocks after createView
      mockVegaView.width.mockClear()
      mockVegaView.height.mockClear()
      mockVegaView.resize.mockClear()
      mockVegaView.runAsync.mockClear()

      // Make resize throw an error
      const resizeError = new Error("Resize failed")
      mockVegaView.resize.mockImplementation(() => {
        throw resizeError
      })

      let resizeResult: boolean = true
      await act(async () => {
        resizeResult = await result.current.resizeView(800, 600)
      })

      // Verify resizeView catches the error and returns false
      expect(resizeResult).toBe(false)
      // The width was set before resize threw
      expect(mockVegaView.width).toHaveBeenCalledWith(800)
    })
  })

  describe("isViewReady", () => {
    it("is false before view is created", () => {
      const element: VegaLiteChartElement = {
        id: "chartId",
        data: null,
        datasets: [],
        spec: "",
        useContainerWidth: false,
        vegaLiteTheme: "",
        selectionMode: [],
        formId: "",
      }

      const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))

      expect(result.current.isViewReady).toBe(false)
    })

    it("is true after view is created", async () => {
      const element: VegaLiteChartElement = {
        id: "chartId",
        data: null,
        datasets: [],
        spec: "",
        useContainerWidth: false,
        vegaLiteTheme: "",
        selectionMode: [],
        formId: "",
      }

      const { result, rerender } = renderHook(() =>
        useVegaEmbed(element, mockWidgetMgr)
      )

      const containerRef = { current: document.createElement("div") }
      await act(async () => {
        await result.current.createView(containerRef, {})
      })

      // Force a re-render to pick up the state change from setIsCreatingView(false)
      rerender()

      expect(result.current.isViewReady).toBe(true)
    })
  })

  describe("exportToPng", () => {
    it("returns null if no vegaView is present", async () => {
      const element: VegaLiteChartElement = {
        id: "chartId",
        data: null,
        datasets: [],
        spec: "",
        useContainerWidth: false,
        vegaLiteTheme: "",
        selectionMode: [],
        formId: "",
      }

      const { result } = renderHook(() => useVegaEmbed(element, mockWidgetMgr))

      await expect(result.current.exportToPng()).resolves.toBeNull()
    })

    it("exports the vega view as a PNG with at least 2x scale", async () => {
      const element: VegaLiteChartElement = {
        id: "chartId",
        data: null,
        datasets: [],
        spec: "",
        useContainerWidth: false,
        vegaLiteTheme: "",
        selectionMode: [],
        formId: "",
      }

      const originalDpr = window.devicePixelRatio
      Object.defineProperty(window, "devicePixelRatio", {
        value: 1,
        configurable: true,
      })

      try {
        const { result } = renderHook(() =>
          useVegaEmbed(element, mockWidgetMgr)
        )

        const containerRef = { current: document.createElement("div") }
        await act(async () => {
          await result.current.createView(containerRef, {})
        })

        await expect(result.current.exportToPng()).resolves.toBe(
          "data:image/png;base64,mock"
        )
        expect(mockVegaView.toImageURL).toHaveBeenCalledWith("png", 2)
      } finally {
        Object.defineProperty(window, "devicePixelRatio", {
          value: originalDpr,
          configurable: true,
        })
      }
    })

    it("uses window.devicePixelRatio when it exceeds 2x", async () => {
      const element: VegaLiteChartElement = {
        id: "chartId",
        data: null,
        datasets: [],
        spec: "",
        useContainerWidth: false,
        vegaLiteTheme: "",
        selectionMode: [],
        formId: "",
      }

      const originalDpr = window.devicePixelRatio
      Object.defineProperty(window, "devicePixelRatio", {
        value: 3,
        configurable: true,
      })

      try {
        const { result } = renderHook(() =>
          useVegaEmbed(element, mockWidgetMgr)
        )

        const containerRef = { current: document.createElement("div") }
        await act(async () => {
          await result.current.createView(containerRef, {})
        })

        await result.current.exportToPng()
        expect(mockVegaView.toImageURL).toHaveBeenCalledWith("png", 3)
      } finally {
        Object.defineProperty(window, "devicePixelRatio", {
          value: originalDpr,
          configurable: true,
        })
      }
    })
  })
})
