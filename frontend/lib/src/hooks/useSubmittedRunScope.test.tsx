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

import type { ReactElement, ReactNode } from "react"

import { act, renderHook } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

import {
  ScriptRunContext,
  type ScriptRunContextProps,
} from "~lib/components/core/ScriptRunContext"
import { ScriptRunState } from "~lib/ScriptRunState"
import { WidgetStateManager } from "~lib/WidgetStateManager"

import { useSubmittedRunScope } from "./useSubmittedRunScope"

function createContextValue(
  overrides: Partial<ScriptRunContextProps> = {}
): ScriptRunContextProps {
  return {
    scriptRunState: ScriptRunState.NOT_RUNNING,
    scriptRunId: "run-1",
    fragmentIdsThisRun: [],
    scriptRunFinishedSequence: 1,
    scriptRunFinishedId: "run-0",
    scriptRunFinishedFragmentIds: [],
    stopScript: vi.fn(),
    ...overrides,
  }
}

function createContextWrapper(): {
  wrapper: ({ children }: { children: ReactNode }) => ReactElement
  updateContext: (overrides: Partial<ScriptRunContextProps>) => void
} {
  let ctx = createContextValue()
  return {
    wrapper: ({ children }: { children: ReactNode }): ReactElement => (
      <ScriptRunContext.Provider value={ctx}>
        {children}
      </ScriptRunContext.Provider>
    ),
    updateContext: (overrides: Partial<ScriptRunContextProps>): void => {
      ctx = createContextValue(overrides)
    },
  }
}

describe("useSubmittedRunScope", () => {
  it("starts idle, enters pending immediately on submit, and clears when matching full-script run finishes", () => {
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    })
    const { wrapper, updateContext } = createContextWrapper()

    const { result, rerender } = renderHook(
      () => useSubmittedRunScope({ widgetMgr, id: "w1" }),
      { wrapper }
    )

    expect(result.current.isRunPending).toBe(false)

    // Enters pending immediately even before scriptRunState changes.
    act(() => {
      result.current.markRunSubmitted()
    })
    expect(result.current.isRunPending).toBe(true)

    // Unrelated in-flight run with the same scriptRunIdAtSubmit finishes -> stay pending.
    updateContext({
      scriptRunId: "run-1",
      scriptRunFinishedId: "run-1",
      scriptRunFinishedSequence: 2,
      scriptRunFinishedFragmentIds: [],
    })
    rerender()
    expect(result.current.isRunPending).toBe(true)

    // The triggered run STARTS (scriptRunId changes to "run-2", while
    // scriptRunFinishedId is still "run-1" from the earlier in-flight finish)
    // -> MUST stay pending and not unlock mid-commit.
    updateContext({
      scriptRunState: ScriptRunState.RUNNING,
      scriptRunId: "run-2",
      scriptRunFinishedId: "run-1",
      scriptRunFinishedSequence: 2,
      scriptRunFinishedFragmentIds: [],
    })
    rerender()
    expect(result.current.isRunPending).toBe(true)

    // Stale sequence (<= submit sequence) -> stay pending.
    updateContext({
      scriptRunId: "run-2",
      scriptRunFinishedId: "run-2",
      scriptRunFinishedSequence: 1,
      scriptRunFinishedFragmentIds: [],
    })
    rerender()
    expect(result.current.isRunPending).toBe(true)

    // Matching full-script run finishes -> clears pending state.
    updateContext({
      scriptRunId: "run-2",
      scriptRunFinishedId: "run-2",
      scriptRunFinishedSequence: 3,
      scriptRunFinishedFragmentIds: [],
    })
    rerender()
    expect(result.current.isRunPending).toBe(false)
  })

  it("ignores unrelated fragment completions and clears on matching fragment or full-script run", () => {
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    })
    const { wrapper, updateContext } = createContextWrapper()

    const { result, rerender } = renderHook(
      () =>
        useSubmittedRunScope({
          widgetMgr,
          id: "w-frag",
          fragmentId: "frag-a",
        }),
      { wrapper }
    )

    act(() => {
      result.current.markRunSubmitted()
    })
    expect(result.current.isRunPending).toBe(true)

    // Unrelated fragment finishes -> stay pending.
    updateContext({
      scriptRunId: "run-2",
      scriptRunFinishedId: "run-2",
      scriptRunFinishedSequence: 2,
      scriptRunFinishedFragmentIds: ["frag-b"],
    })
    rerender()
    expect(result.current.isRunPending).toBe(true)

    // Matching fragment finishes -> clears.
    updateContext({
      scriptRunId: "run-3",
      scriptRunFinishedId: "run-3",
      scriptRunFinishedSequence: 3,
      scriptRunFinishedFragmentIds: ["frag-b", "frag-a"],
    })
    rerender()
    expect(result.current.isRunPending).toBe(false)

    // Full-script run also supersedes and clears a fragment submission.
    act(() => {
      result.current.markRunSubmitted()
    })
    expect(result.current.isRunPending).toBe(true)

    updateContext({
      scriptRunId: "run-4",
      scriptRunFinishedId: "run-4",
      scriptRunFinishedSequence: 4,
      scriptRunFinishedFragmentIds: [],
    })
    rerender()
    expect(result.current.isRunPending).toBe(false)
  })

  it("persists pending state across remount when widgetMgr is provided", () => {
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    })
    const { wrapper, updateContext } = createContextWrapper()

    const first = renderHook(
      () => useSubmittedRunScope({ widgetMgr, id: "w-remount" }),
      { wrapper }
    )
    act(() => {
      first.result.current.markRunSubmitted()
    })
    expect(first.result.current.isRunPending).toBe(true)
    first.unmount()

    const second = renderHook(
      () => useSubmittedRunScope({ widgetMgr, id: "w-remount" }),
      { wrapper }
    )
    expect(second.result.current.isRunPending).toBe(true)

    updateContext({
      scriptRunId: "run-2",
      scriptRunFinishedId: "run-2",
      scriptRunFinishedSequence: 2,
      scriptRunFinishedFragmentIds: [],
    })
    second.rerender()
    expect(second.result.current.isRunPending).toBe(false)
  })

  it("works cleanly when widgetMgr is undefined", () => {
    const { wrapper, updateContext } = createContextWrapper()

    const { result, rerender } = renderHook(
      () => useSubmittedRunScope({ widgetMgr: undefined, id: "w-no-mgr" }),
      { wrapper }
    )

    expect(result.current.isRunPending).toBe(false)
    act(() => {
      result.current.markRunSubmitted()
    })
    expect(result.current.isRunPending).toBe(true)

    updateContext({
      scriptRunId: "run-2",
      scriptRunFinishedId: "run-2",
      scriptRunFinishedSequence: 2,
      scriptRunFinishedFragmentIds: [],
    })
    rerender()
    expect(result.current.isRunPending).toBe(false)
  })

  it("keeps lock across FINISHED_EARLY_FOR_RERUN when keepLockedOnEarlyRerun is true", () => {
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    })
    const { wrapper, updateContext } = createContextWrapper()

    const { result, rerender } = renderHook(
      () =>
        useSubmittedRunScope({
          widgetMgr,
          id: "w-early",
          fragmentId: "frag-a",
          keepLockedOnEarlyRerun: true,
        }),
      { wrapper }
    )

    act(() => {
      result.current.markRunSubmitted()
    })
    expect(result.current.isRunPending).toBe(true)

    // Matching fragment finishes with FINISHED_EARLY_FOR_RERUN (e.g. a queued
    // run_every tick dropped its unflushed clear delta) -> stay locked.
    updateContext({
      scriptRunId: "run-2",
      scriptRunFinishedId: "run-2",
      scriptRunFinishedSequence: 2,
      scriptRunFinishedFragmentIds: ["frag-a"],
      scriptRunFinishedEarly: true,
    })
    rerender()
    expect(result.current.isRunPending).toBe(true)

    // Replacement run completes with a terminal finish -> unlocks.
    updateContext({
      scriptRunId: "run-3",
      scriptRunFinishedId: "run-3",
      scriptRunFinishedSequence: 3,
      scriptRunFinishedFragmentIds: ["frag-a"],
      scriptRunFinishedEarly: false,
    })
    rerender()
    expect(result.current.isRunPending).toBe(false)
  })

  it("unlocks after unmount when its own run finishes and an unrelated fragment finishes before remount", () => {
    const widgetMgr = new WidgetStateManager({
      sendRerunBackMsg: vi.fn(),
      formsDataChanged: vi.fn(),
    })
    const { wrapper, updateContext } = createContextWrapper()

    const first = renderHook(
      () =>
        useSubmittedRunScope({
          widgetMgr,
          id: "w-popover",
          keepLockedOnEarlyRerun: true,
        }),
      { wrapper }
    )

    act(() => {
      first.result.current.markRunSubmitted()
    })
    expect(first.result.current.isRunPending).toBe(true)

    // Widget unmounts (e.g. popover closes) while its full-script save runs.
    first.unmount()

    // While unmounted:
    // 1) Its full-script save finishes terminally at sequence 2 (run-2).
    // 2) An unrelated run_every fragment finishes at sequence 3 (run-3),
    //    replacing the single latest scalar scriptRunFinished* fields.
    const terminalByScope = new Map([
      ["", { sequence: 2, scriptRunId: "run-2" }],
      ["frag-timer", { sequence: 3, scriptRunId: "run-3" }],
    ])
    updateContext({
      scriptRunId: "run-3",
      scriptRunFinishedId: "run-3",
      scriptRunFinishedSequence: 3,
      scriptRunFinishedFragmentIds: ["frag-timer"],
      scriptRunFinishedEarly: false,
      scriptRunFinishedByScope: terminalByScope,
      scriptRunTerminalFinishedByScope: terminalByScope,
    })

    // Widget remounts and observes the full-script completion in
    // scriptRunTerminalFinishedByScope -> unlocks immediately.
    const second = renderHook(
      () =>
        useSubmittedRunScope({
          widgetMgr,
          id: "w-popover",
          keepLockedOnEarlyRerun: true,
        }),
      { wrapper }
    )
    expect(second.result.current.isRunPending).toBe(false)
  })
})
