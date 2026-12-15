# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2026)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

import collections
import threading
from typing import TYPE_CHECKING

from streamlit.runtime.scriptrunner_utils.parallel_fragment_stats import (
    ParallelFragmentUsageStats,
)
from streamlit.runtime.scriptrunner_utils.run_stats import RunStats
from streamlit.runtime.scriptrunner_utils.thread_safe_set import ThreadSafeSet

if TYPE_CHECKING:
    from streamlit.proto.PageProfile_pb2 import Command


class SharedRunState:
    """Thread-safe container for shared mutable state during a script run.

    A single instance is shared across the main thread and all worker threads.
    Callers access state only through synchronized methods — direct field
    access to the underlying data structures is not exposed.
    """

    def __init__(self) -> None:
        self.widget_ids_this_run: ThreadSafeSet[str] = ThreadSafeSet()
        self.widget_user_keys_this_run: ThreadSafeSet[str] = ThreadSafeSet()
        self.form_ids_this_run: ThreadSafeSet[str] = ThreadSafeSet()
        self.new_fragment_ids: ThreadSafeSet[str] = ThreadSafeSet()

        # Maps each fragment user key to the id of the fragment definition that
        # claimed it this run, so multiple call sites of one keyed fragment don't
        # collide while two different definitions sharing a key do.
        self._fragment_user_keys_lock = threading.Lock()
        self._fragment_user_keys_this_run: dict[str, str] = {}

        self._telemetry_lock = threading.Lock()
        self._tracked_commands: list[Command] = []
        self._tracked_commands_counter: collections.Counter[str] = collections.Counter()
        self._page_run_every_seconds: float | None = None

        # reset() replaces these rather than clearing them, so a cached call,
        # timed query or parallel fragment still running from the previous run
        # finishes into that run's totals. A Snowpark query is counted on the
        # run that receives its callback.
        self.stats = RunStats()
        self.parallel_fragments = ParallelFragmentUsageStats(self.stats)

    def reset(self) -> None:
        """Re-initialize all shared mutable state for a new script run.

        Must only be called from the main script thread before parallel
        dispatch.
        """
        self.widget_ids_this_run.clear()
        self.widget_user_keys_this_run.clear()
        self.form_ids_this_run.clear()
        self.new_fragment_ids.clear()

        with self._fragment_user_keys_lock:
            self._fragment_user_keys_this_run.clear()

        with self._telemetry_lock:
            self._tracked_commands = []
            self._tracked_commands_counter = collections.Counter()
            self._page_run_every_seconds = None

        self.stats = RunStats()
        self.parallel_fragments = ParallelFragmentUsageStats(self.stats)

    @property
    def tracked_commands(self) -> tuple[Command, ...]:
        """An immutable snapshot of tracked commands."""
        with self._telemetry_lock:
            return tuple(self._tracked_commands)

    @property
    def tracked_commands_count(self) -> int:
        """The number of commands stored in the tracked list (capped)."""
        with self._telemetry_lock:
            return len(self._tracked_commands)

    def track_command(
        self, command: Command, *, max_per_command: int, max_total: int
    ) -> bool:
        """Atomically record a command, enforcing both caps.

        - If the list already holds ``max_total`` commands, drop the command
          without counting it, matching the fast-path check in
          ``gather_metrics``.
        - Otherwise, count it, and append it if its name is under
          ``max_per_command``.

        Returns whether the command was appended to the list.
        """
        with self._telemetry_lock:
            if len(self._tracked_commands) >= max_total:
                return False
            is_appended = self._tracked_commands_counter[command.name] < max_per_command
            if is_appended:
                self._tracked_commands.append(command)
            self._tracked_commands_counter.update([command.name])
            return is_appended

    def command_count_for(self, name: str) -> int:
        """Return how many times a command name has been tracked."""
        with self._telemetry_lock:
            return self._tracked_commands_counter[name]

    @property
    def page_run_every_seconds(self) -> float | None:
        """Resolved ``st.set_page_config(run_every=...)`` interval in seconds for this run."""
        with self._telemetry_lock:
            return self._page_run_every_seconds

    def set_page_run_every_seconds(self, seconds: float | None) -> None:
        """Record the resolved page-level ``run_every`` interval for this run."""
        with self._telemetry_lock:
            self._page_run_every_seconds = seconds

    def register_fragment_user_key(self, user_key: str, definition_id: str) -> bool:
        """Atomically claim a fragment user key for the given definition this run.

        Returns True if the key is free or already held by the same fragment
        definition (multiple call sites of one keyed fragment), and False if a
        different definition already claimed it this run (a duplicate-key
        collision).
        """
        with self._fragment_user_keys_lock:
            existing_definition_id = self._fragment_user_keys_this_run.setdefault(
                user_key, definition_id
            )
            return existing_definition_id == definition_id
