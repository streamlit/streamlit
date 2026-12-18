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

import { useCallback, useContext, useEffect, useState } from "react"

import { isNullOrEmptyString } from "@streamlit/utils"

import {
  ScriptRunContext,
  type ScriptRunFinishedInfo,
} from "~lib/components/core/ScriptRunContext"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

const SUBMITTED_RUN_SCOPE_KEY = "submittedRunScope"

/**
 * Snapshot of the run state at submission, used to pick the script finish that
 * re-enables the widget.
 */
interface SubmittedRunScope {
  /** The fragment that owns the widget, or null for a page-level widget. */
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

export interface UseSubmittedRunScopeParams {
  /** Widget state manager used to persist pending state across remounts. */
  widgetMgr: WidgetStateManager | undefined
  /** Unique widget element id. */
  id: string
  /** Optional owning fragment id (empty string or undefined for full-script). */
  fragmentId?: string
  /**
   * When true, keep the lock active across `FINISHED_EARLY_FOR_RERUN`
   * finishes (where a queued rerun dropped unflushed deltas) until the
   * replacement run completes with a terminal finish.
   */
  keepLockedOnEarlyRerun?: boolean
}

export interface UseSubmittedRunScopeReturn {
  /** True from submission until the matching script or fragment run finishes. */
  isRunPending: boolean
  /** Mark that this widget just triggered a rerun that should disable input until finished. */
  markRunSubmitted: () => void
}

/**
 * Tracks a widget-triggered rerun from submission through completion, closing
 * the brief window before the server reports `SCRIPT_STARTED` and surviving
 * remounts via `WidgetStateManager` element state when available.
 */
export function useSubmittedRunScope({
  widgetMgr,
  id,
  fragmentId,
  keepLockedOnEarlyRerun = false,
}: UseSubmittedRunScopeParams): UseSubmittedRunScopeReturn {
  const {
    scriptRunFinishedByScope,
    scriptRunFinishedEarly = false,
    scriptRunFinishedFragmentIds,
    scriptRunFinishedId,
    scriptRunFinishedSequence,
    scriptRunId,
    scriptRunTerminalFinishedByScope,
  } = useContext(ScriptRunContext)

  const canPersist = widgetMgr !== undefined && !isNullOrEmptyString(id)

  const [submittedRunScope, setSubmittedRunScopeInternal] = useState<
    SubmittedRunScope | undefined
  >(() =>
    canPersist
      ? widgetMgr.getElementState<SubmittedRunScope | undefined>(
          id,
          SUBMITTED_RUN_SCOPE_KEY
        )
      : undefined
  )

  const setSubmittedRunScope = useCallback(
    (nextScope: SubmittedRunScope | undefined): void => {
      if (canPersist) {
        widgetMgr.setElementState(id, SUBMITTED_RUN_SCOPE_KEY, nextScope)
      }
      setSubmittedRunScopeInternal(nextScope)
    },
    [canPersist, widgetMgr, id]
  )

  // Ignore scriptFinished events that cannot complete our submitted run:
  // - finishes observed at or before submission (sequence guard),
  // - finishes for the run already active at submission (comparing
  //   scriptRunFinishedId rather than the active scriptRunId ensures an
  //   already-in-flight run finishing never unlocks the widget once the
  //   triggered run starts), and
  // - early-rerun finishes when keepLockedOnEarlyRerun is enabled.
  // Accept a later full-script finish or one covering the widget's fragment.
  useEffect(() => {
    if (submittedRunScope === undefined) {
      return
    }

    const byScope = keepLockedOnEarlyRerun
      ? scriptRunTerminalFinishedByScope
      : scriptRunFinishedByScope
    if (byScope !== undefined) {
      const matchesScope = (
        info: ScriptRunFinishedInfo | undefined
      ): boolean =>
        info !== undefined &&
        info.sequence > submittedRunScope.scriptRunFinishedSequence &&
        info.scriptRunId !== submittedRunScope.scriptRunIdAtSubmit

      const fullScriptFinish = byScope.get("")
      const fragmentFinish =
        submittedRunScope.fragmentId !== null
          ? byScope.get(submittedRunScope.fragmentId)
          : undefined
      if (matchesScope(fullScriptFinish) || matchesScope(fragmentFinish)) {
        setSubmittedRunScope(undefined)
      }
      return
    }

    if (
      scriptRunFinishedSequence <=
        submittedRunScope.scriptRunFinishedSequence ||
      scriptRunFinishedId === submittedRunScope.scriptRunIdAtSubmit ||
      (keepLockedOnEarlyRerun && scriptRunFinishedEarly)
    ) {
      return
    }

    const isFullScriptRun = scriptRunFinishedFragmentIds.length === 0
    const matchesSubmittedFragment =
      submittedRunScope.fragmentId !== null &&
      scriptRunFinishedFragmentIds.includes(submittedRunScope.fragmentId)

    if (isFullScriptRun || matchesSubmittedFragment) {
      setSubmittedRunScope(undefined)
    }
  }, [
    keepLockedOnEarlyRerun,
    scriptRunFinishedByScope,
    scriptRunFinishedEarly,
    scriptRunFinishedFragmentIds,
    scriptRunFinishedId,
    scriptRunFinishedSequence,
    scriptRunTerminalFinishedByScope,
    submittedRunScope,
    setSubmittedRunScope,
  ])

  const markRunSubmitted = useCallback((): void => {
    // `fragmentId` can be an empty string for top-level (non-fragment) widgets
    // because it comes from a protobuf string field. Normalize empty values to
    // null so the run-scope matcher treats them as full-script runs.
    setSubmittedRunScope({
      fragmentId: isNullOrEmptyString(fragmentId) ? null : fragmentId,
      scriptRunIdAtSubmit: scriptRunId,
      scriptRunFinishedSequence,
    })
  }, [
    fragmentId,
    scriptRunId,
    scriptRunFinishedSequence,
    setSubmittedRunScope,
  ])

  return {
    isRunPending: submittedRunScope !== undefined,
    markRunSubmitted,
  }
}
