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

from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from streamlit.runtime.scriptrunner_utils.exceptions import (
    RerunException,
    StopException,
)
from streamlit.runtime.state.session_state import _RUN_EPOCH_LOCAL, _UNSET

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable, Generator, Mapping

    from streamlit.proto.WidgetStates_pb2 import WidgetState as WidgetStateProto
    from streamlit.proto.WidgetStates_pb2 import WidgetStates as WidgetStatesProto
    from streamlit.runtime.state.common import RegisterWidgetResult, T, WidgetMetadata
    from streamlit.runtime.state.query_params import QueryParams
    from streamlit.runtime.state.session_state import SessionState


class SafeSessionState:
    """Thread-safe wrapper around SessionState.

    When AppSession gets a re-run request, it can interrupt its existing
    ScriptRunner and spin up a new ScriptRunner to handle the request.
    When this happens, the existing ScriptRunner will continue executing
    its script until it reaches a yield point - but during this time, it
    must not mutate its SessionState.
    """

    _state: SessionState
    _lock: threading.RLock
    _yield_callback: Callable[[], None]
    _emitted_reset_tokens: dict[str, str]
    _run_epoch: int

    def __init__(self, state: SessionState, yield_callback: Callable[[], None]) -> None:
        # Fields must be set using the object's setattr method to avoid
        # infinite recursion from trying to look up the fields we're setting.
        object.__setattr__(self, "_state", state)
        # Share the underlying SessionState's lock so concurrent ScriptRunners
        # (under runner.fastReruns) serialize all SessionState access.
        object.__setattr__(self, "_lock", state._lock)
        object.__setattr__(self, "_yield_callback", yield_callback)
        object.__setattr__(self, "_emitted_reset_tokens", {})
        # Snapshot the current epoch without acquiring state._lock because
        # __init__ runs on the server event loop in AppSession._create_scriptrunner;
        # reruns update _run_epoch atomically under state._lock in on_script_will_rerun.
        object.__setattr__(self, "_run_epoch", state._run_epoch)

    def register_widget(
        self, metadata: WidgetMetadata[T], user_key: str | None
    ) -> RegisterWidgetResult[T]:
        self._yield_callback()
        with self._lock:
            return self._state.register_widget(metadata, user_key)

    def on_script_will_rerun(
        self,
        fresh_widget_states: WidgetStatesProto | None,
        *,
        replay_trigger_states: WidgetStatesProto | None = None,
        replay_trigger_values: Mapping[str, Any] | None = None,
        is_history_navigation: bool = False,
    ) -> None:
        self._yield_callback()
        self._emitted_reset_tokens.clear()

        def _record_run_epoch(epoch: int) -> None:
            # Bypass SafeSessionState.__setattr__ (which writes to session state).
            object.__setattr__(self, "_run_epoch", epoch)  # noqa: PLC2801

        prev_receiver = getattr(_RUN_EPOCH_LOCAL, "receiver", None)
        _RUN_EPOCH_LOCAL.receiver = _record_run_epoch
        try:
            # SessionState.on_script_will_rerun advances _run_epoch, ingests
            # widget states, records tracked changes, and collects Path-1
            # callbacks in one critical section (recording _run_epoch before any
            # callback can raise or stop), then releases the lock while invoking
            # user callbacks so a blocking callback never stalls a fastReruns
            # replacement runner.
            self._state.on_script_will_rerun(
                fresh_widget_states,
                replay_trigger_states=replay_trigger_states,
                replay_trigger_values=replay_trigger_values,
                is_history_navigation=is_history_navigation,
            )
        finally:
            _RUN_EPOCH_LOCAL.receiver = prev_receiver

    def on_script_finished(
        self,
        widget_ids_this_run: frozenset[str],
        *,
        remove_stale_widgets: bool = True,
    ) -> None:
        with self._lock:
            emitted_tokens = dict(self._emitted_reset_tokens)
            self._emitted_reset_tokens.clear()
            self._state.on_script_finished(
                widget_ids_this_run,
                remove_stale_widgets=remove_stale_widgets,
                emitted_reset_tokens=emitted_tokens,
                run_epoch=self._run_epoch,
            )

    def maybe_check_serializable(self) -> None:
        with self._lock:
            self._state.maybe_check_serializable()

    def get_widget_states(self) -> list[WidgetStateProto]:
        """Return a list of serialized widget values for each widget with a value."""
        with self._lock:
            return self._state.get_widget_states()

    def is_new_state_value(self, user_key: str) -> bool:
        with self._lock:
            return self._state.is_new_state_value(user_key)

    def was_set_by_callback(self, user_key: str) -> bool:
        with self._lock:
            return self._state.was_set_by_callback(user_key)

    def reset_state_value(self, user_key: str, value: Any | None) -> None:
        """Reset a new session state value to a given value
        without triggering the "state value cannot be modified" error.
        """
        self._yield_callback()
        with self._lock:
            self._state.reset_state_value(user_key, value)

    def get_incoming_widget_wire_bytes(self, widget_id: str) -> bytes | None:
        """Return the raw serialized ``WidgetStateProto`` bytes for ``widget_id``
        from the interaction that triggered this run, if any.
        """
        with self._lock:
            return self._state.get_incoming_widget_wire_bytes(widget_id)

    def claim_widget_change(self, widget_id: str) -> bool:
        """Atomically claim ``widget_id``'s incoming change after a yield check
        so only one runner processes a batch and failed attempts are not retried.
        """
        self._yield_callback()
        with self._lock:
            return self._state.claim_widget_change(widget_id)

    def release_widget_change_claim(self, widget_id: str) -> None:
        """Release the in-flight claim for ``widget_id`` after its callback exits."""
        with self._lock:
            self._state.release_widget_change_claim(widget_id)

    def is_widget_change_in_flight(self, widget_id: str) -> bool:
        """Return whether another runner is currently executing a claimed change for ``widget_id``."""
        with self._lock:
            return self._state.is_widget_change_in_flight(widget_id)

    def record_emitted_widget_reset(self, widget_id: str, reset_token: str) -> None:
        """Record that this runner enqueued a clear delta for ``reset_token``
        so only this runner's completed finish can retire it.
        """
        with self._lock:
            self._emitted_reset_tokens[widget_id] = reset_token

    def reset_widget_value(
        self,
        widget_id: str,
        value: Any,
        *,
        expected_value: Any = _UNSET,
        expected_wire_bytes: bytes | None = None,
        reset_token: str = "",
    ) -> bool:
        """Reset a widget's value so this run and the next rerun both observe ``value``."""
        try:
            self._yield_callback()
        except (RerunException, StopException):
            # Record the completed batch via compare-and-clear before
            # propagating a rerun or fastReruns StopException so a completed
            # write cannot replay against shifted rows, while newer pending
            # submissions are protected by expected_value.
            with self._lock:
                self._state.reset_widget_value(
                    widget_id,
                    value,
                    expected_value=expected_value,
                    expected_wire_bytes=expected_wire_bytes,
                    reset_token=reset_token,
                )
            raise
        with self._lock:
            return self._state.reset_widget_value(
                widget_id,
                value,
                expected_value=expected_value,
                expected_wire_bytes=expected_wire_bytes,
                reset_token=reset_token,
            )

    def get_pending_widget_reset_token(self, widget_id: str) -> str | None:
        """Return the reset token if the widget's next render must tell the
        browser to discard a consumed value, or ``None`` otherwise.
        """
        with self._lock:
            return self._state.get_pending_widget_reset_token(widget_id)

    def acknowledge_widget_reset_token(self, widget_id: str, reset_token: str) -> None:
        """Retire a pending reset token once a browser submission proves it
        already applied that clear delta.
        """
        with self._lock:
            self._state.acknowledge_widget_reset_token(widget_id, reset_token)

    def set_pre_run_value(self, user_key: str, value: Any) -> None:
        """Set a session_state value outside an active script run (for AppTest)."""
        self._yield_callback()
        with self._lock:
            self._state.set_pre_run_value(user_key, value)

    @property
    def filtered_state(self) -> dict[str, Any]:
        """The combined session and widget state, excluding keyless widgets."""
        with self._lock:
            return self._state.filtered_state

    def __getitem__(self, key: str) -> Any:
        self._yield_callback()
        with self._lock:
            return self._state[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self._yield_callback()
        with self._lock:
            self._state[key] = value

    def __delitem__(self, key: str) -> None:
        self._yield_callback()
        with self._lock:
            del self._state[key]

    def __contains__(self, key: str) -> bool:
        self._yield_callback()
        with self._lock:
            return key in self._state

    def __getattr__(self, key: str) -> Any:
        try:
            return self[key]
        except KeyError:
            raise AttributeError(f"{key} not found in session_state.")

    def __setattr__(self, key: str, value: Any) -> None:
        self[key] = value

    def __delattr__(self, key: str) -> None:
        try:
            del self[key]
        except KeyError:
            raise AttributeError(f"{key} not found in session_state.")

    def __repr__(self) -> str:
        """Presents itself as a simple dict of the underlying SessionState instance."""
        kv = ((k, self._state[k]) for k in self._state._keys())
        s = ", ".join(f"{k}: {v!r}" for k, v in kv)
        return f"{{{s}}}"

    @contextmanager
    def query_params(self) -> Generator[QueryParams, None, None]:
        self._yield_callback()
        with self._lock:
            yield self._state.query_params
