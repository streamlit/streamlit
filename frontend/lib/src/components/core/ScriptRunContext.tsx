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

import { createContext } from "react"

import { ScriptRunState } from "~lib/ScriptRunState"

export const INITIAL_SCRIPT_RUN_ID = "<null>"

export interface ScriptRunFinishedInfo {
  sequence: number
  scriptRunId: string
}

export interface ScriptRunContextProps {
  /**
   * The app's current ScriptRunState. This is used in combination with
   * scriptRunId to prune stale elements. It's also used by the app to
   * display the "running man" indicator when the app's script is being re-run.
   *
   * This context is optimized for components that need to react to script
   * execution state changes without re-rendering on unrelated updates.
   *
   * Consumed by: BlockNodeRenderer, ElementNodeRenderer, Tabs, Form
   * @see Block
   * @see ElementNodeRenderer
   * @see Tabs
   * @see Form
   */
  scriptRunState: ScriptRunState

  /**
   * The ID of the current "script run". When a Streamlit script is re-run
   * (usually as a result of the user interacting with a widget), the Streamlit
   * backend sends a new scriptRunId to the frontend. When the script run ends,
   * the frontend discards "stale" elements (that is, elements with a non-current
   * scriptRunId).
   *
   * Consumed by: BlockNodeRenderer, ElementNodeRenderer, Tabs
   * @see Block
   * @see ElementNodeRenderer
   * @see Tabs
   */
  scriptRunId: string

  /**
   * The IDs of the fragments that the current script run corresponds to. If the
   * current script run isn't due to a fragment, this field is falsy.
   *
   * Consumed by: BlockNodeRenderer
   * @see Block
   */
  fragmentIdsThisRun: Array<string>

  /**
   * Lets widgets detect that a run finished. Bumped on every scriptFinished
   * message (a monotonic counter, so consecutive finishes stay distinct).
   *
   * Consumed by: ChatInput, DataFrame (via useSubmittedRunScope), TextInput
   */
  scriptRunFinishedSequence: number

  /**
   * The `scriptRunId` of the run that just finished. Widgets compare it with
   * the run ID that was active when they submitted, so a run already in flight
   * cannot count as the run their submission triggered.
   *
   * Consumed by: ChatInput, DataFrame (via useSubmittedRunScope)
   */
  scriptRunFinishedId: string

  /**
   * IDs of the fragments that ran in the run that just finished; empty for a
   * full-script run. One run can include several fragments (for example,
   * several run_every reruns coming due at once). Fragments whose output was
   * dropped are left out, so their widgets stay locked until that fragment's
   * own rerun finishes.
   *
   * Consumed by: ChatInput, DataFrame (via useSubmittedRunScope)
   */
  scriptRunFinishedFragmentIds: Array<string>

  /**
   * True when the most recent scriptFinished message ended with
   * `FINISHED_EARLY_FOR_RERUN` (output superseded by a queued rerun).
   *
   * Consumed by: DataFrame (via useSubmittedRunScope)
   */
  scriptRunFinishedEarly?: boolean

  /**
   * Latest attributed finish per scope (`""` for full-script runs, or a
   * fragment ID). Allows widgets that unmount while a run is in flight and
   * remount after an unrelated fragment finishes to observe their own run's
   * completion.
   *
   * Consumed by: ChatInput, DataFrame (via useSubmittedRunScope)
   */
  scriptRunFinishedByScope?: ReadonlyMap<string, ScriptRunFinishedInfo>

  /**
   * Latest terminal (non-`FINISHED_EARLY_FOR_RERUN`) finish per scope.
   *
   * Consumed by: DataFrame (via useSubmittedRunScope)
   */
  scriptRunTerminalFinishedByScope?: ReadonlyMap<string, ScriptRunFinishedInfo>

  /**
   * Stops the currently running script. Used by widgets that provide a stop
   * button (e.g. st.chat_input with submit_mode="stop").
   *
   * Consumed by: ChatInput
   */
  stopScript: () => void
}

// No-op default for stopScript to avoid null checks
const noop = (): void => {}

/**
 * ScriptRunContext provides script execution state throughout the app.
 *
 * We provide safe default values to prevent crashes during initial render
 * before the App component has fully initialized. These are the same default
 * placeholder values as App.tsx.
 */
export const ScriptRunContext = createContext<ScriptRunContextProps>({
  scriptRunState: ScriptRunState.NOT_RUNNING,
  scriptRunId: INITIAL_SCRIPT_RUN_ID,
  fragmentIdsThisRun: [],
  scriptRunFinishedSequence: 0,
  scriptRunFinishedId: INITIAL_SCRIPT_RUN_ID,
  scriptRunFinishedFragmentIds: [],
  scriptRunFinishedEarly: false,
  stopScript: noop,
})

// Set the context display name for React DevTools
ScriptRunContext.displayName = "ScriptRunContext"
