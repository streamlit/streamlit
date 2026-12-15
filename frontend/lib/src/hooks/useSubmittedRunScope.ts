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

import { ScriptRunContext } from "~lib/components/core/ScriptRunContext"
import type { WidgetStateManager } from "~lib/WidgetStateManager"

const SUBMITTED_RUN_SCOPE_KEY = "submittedRunScope"

/**
 * Record the active run and completion count at submission. Re-enable on a
 * later completion of the owning fragment or the full app, excluding the run
 * that was active when the widget submitted.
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
    scriptRunFinishedEarly = false,
    scriptRunFinishedFragmentIds,
    scriptRunFinishedId,
    scriptRunFinishedSequence,
    scriptRunId,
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

  // Stop tracking the submission once the run this widget triggered finishes.
  // We act on a scriptFinished only when it:
  //   1. arrives after the submission (sequence guard), and
  //   2. reports a finished run ID different from the run that was active at
  //      submit time. Comparing scriptRunFinishedId (rather than the active
  //      scriptRunId) ensures an already-in-flight run finishing never unlocks
  //      the widget when the triggered commit run starts.
  // We then re-enable when the completion matches our run: the same fragment,
  // or any full-script run (which supersedes pending fragment work and also
  // covers st.rerun(), stops, and compile errors that report no fragment ids).
  useEffect(() => {
    if (
      submittedRunScope === undefined ||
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
    scriptRunFinishedEarly,
    scriptRunFinishedFragmentIds,
    scriptRunFinishedId,
    scriptRunFinishedSequence,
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
