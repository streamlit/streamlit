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

import functools
import pickle  # noqa: S403
from collections.abc import (
    Callable,
    Collection,
    Iterator,
    KeysView,
    Mapping,
    MutableMapping,
    Sequence,
)
from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Literal,
    TypeAlias,
    cast,
)

from streamlit import config, util
from streamlit.errors import (
    StreamlitValueAssignmentNotAllowedError,
    StreamlitWidgetAlreadyInstantiatedError,
    UnserializableSessionStateError,
)
from streamlit.logger import get_logger
from streamlit.proto.WidgetStates_pb2 import WidgetState as WidgetStateProto
from streamlit.proto.WidgetStates_pb2 import WidgetStates as WidgetStatesProto
from streamlit.runtime.runtime_util import (
    WidgetStateSizeError,
    get_max_widget_state_size_bytes,
)
from streamlit.runtime.scriptrunner_utils.script_requests import (
    _TRIGGER_PROTO_FIELDS,
    _coalesce_replay_trigger_states,
    _coalesce_replay_trigger_values,
    _has_active_trigger_value,
)
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    RunLocation,
    ScriptRunContext,
    ThreadState,
    get_script_run_ctx,
)
from streamlit.runtime.state import widget_checks
from streamlit.runtime.state.common import (
    RegisterWidgetResult,
    T,
    ValueFieldName,
    WidgetArgs,
    WidgetCallback,
    WidgetMetadata,
    is_element_id,
    is_keyed_element_id,
    pack_widget_state_value,
    unpack_widget_state_value,
)
from streamlit.runtime.state.presentation import apply_presenter
from streamlit.runtime.state.query_params import (
    QueryParams,
    is_empty_url_value,
    parse_url_param,
)
from streamlit.runtime.stats import (
    CACHE_MEMORY_FAMILY,
    CacheStat,
    StatsProvider,
    group_cache_stats,
)

_LOGGER: Final = get_logger(__name__)

if TYPE_CHECKING:
    from streamlit.runtime.fragment import FragmentStorage
    from streamlit.runtime.scriptrunner import RerunData
    from streamlit.runtime.session_manager import SessionManager


MISSING_SESSION_STATE_VALUE: Final = object()


STREAMLIT_INTERNAL_KEY_PREFIX: Final = "$$STREAMLIT_INTERNAL_KEY"
SCRIPT_RUN_WITHOUT_ERRORS_KEY: Final = (
    f"{STREAMLIT_INTERNAL_KEY_PREFIX}_SCRIPT_RUN_WITHOUT_ERRORS"
)


def _sanitize_url_array(
    parsed: list[str],
    *,
    valid_options: list[str] | None,
    max_length: int | None,
    allow_duplicates: bool = False,
) -> list[str] | None:
    """Sanitize a URL-parsed string array by filtering invalid values,
    optionally removing duplicates, and enforcing a maximum length.

    Returns the sanitized list if any changes were made, or None if the
    input required no sanitization.
    """
    result = parsed

    # Remove values not in the valid options list.
    if valid_options is not None:
        result = [v for v in result if v in valid_options]

    # Deduplicate while preserving order. Skipped when allow_duplicates is
    # True (e.g., select_slider range mode where ?color=red&color=red is a
    # valid zero-width range).
    if not allow_duplicates:
        seen: set[str] = set()
        deduped: list[str] = []
        for v in result:
            if v not in seen:
                seen.add(v)
                deduped.append(v)
        if len(deduped) < len(result):
            result = deduped

    # Truncate to max_length (e.g. multiselect max_selections).
    if max_length is not None and max_length > 0 and len(result) > max_length:
        result = result[:max_length]

    return result if result != parsed else None


def _validate_url_value(metadata: WidgetMetadata[T], value: T) -> tuple[T, bool]:
    """Check a value seeded from the URL against the widget's validator.

    Accepts a label several options share, matching the browser boundary. When
    the validator refuses the value and ``metadata.url_repairer`` returns a
    repaired wire value, such as text past ``max_chars`` cut to the limit,
    deserializes and validates the repaired value again.

    Returns
    -------
    tuple[T, bool]
        The value, repaired where it could be, and whether it is valid.
    """
    validator = metadata.validator
    if validator is None:
        return value, True
    wire = metadata.serializer(value)
    violation = validator(wire, value=value)
    if widget_checks.browser_refuses(violation) and metadata.url_repairer is not None:
        repaired = metadata.url_repairer(wire, violation)
        if repaired is not None:
            value = metadata.deserializer(repaired)
            violation = validator(metadata.serializer(value), value=value)
    return value, not widget_checks.browser_refuses(violation)


# Wire fields whose client proto ``cache_value`` always copies onto the cached
# ``Value`` so ``register_widget`` compares the labels the client sent instead
# of reserializing with a ``format_func`` that may read changed state. ``None``
# retains an unset proto, such as a cleared selectbox.
_INCOMING_WIRE_LABEL_FIELDS: Final[frozenset[ValueFieldName | None]] = frozenset(
    {"string_array_value", None}
)


@dataclass(frozen=True, slots=True)
class Serialized:
    """A widget value that's serialized to a protobuf. Immutable."""

    value: WidgetStateProto


@dataclass(frozen=True, slots=True)
class Value:
    """A widget value that's not serialized. Immutable."""

    value: Any
    # The WidgetState field the client sent this value in. get_serialized
    # writes the value back to that field. None means the registered
    # `value_type`, used for:
    # - a value the server set,
    # - a value sent with no field set.
    wire_field: ValueFieldName | None = None
    # The WidgetState proto the client sent (for label fields only), so
    # register_widget reads the labels the client actually holds.
    wire_proto: WidgetStateProto | None = field(default=None, compare=False)


WState: TypeAlias = Value | Serialized


@dataclass(slots=True)
class WStates(MutableMapping[str, Any]):
    """A mapping of widget IDs to values. Widget values can be stored in
    serialized or deserialized form, but when values are retrieved from the
    mapping, they'll always be deserialized.
    """

    states: dict[str, WState] = field(default_factory=dict)
    widget_metadata: dict[str, WidgetMetadata[Any]] = field(default_factory=dict)
    # The widgets registered by the latest run that covered them. A full run
    # covers every widget, and a fragment run only its fragment's widgets and
    # those of the nested fragments it removed. Only registration adds an ID;
    # SessionState.prune_rendered_widgets removes the ones a run covered but
    # did not register. Like the metadata, it survives `clear`.
    rendered_ids: set[str] = field(default_factory=set)

    def __repr__(self) -> str:
        return util.repr_(self)

    def __getitem__(self, k: str) -> Any:
        """Return the value of the widget with the given key.
        If the widget's value is currently stored in serialized form, it
        will be deserialized first.
        """
        wstate = self.states.get(k)
        if wstate is None:
            raise KeyError(k)

        if isinstance(wstate, Value):
            # The widget's value is already deserialized - return it directly.
            return wstate.value

        # The widget's value is serialized. We deserialize it, and return
        # the deserialized value.

        metadata = self.widget_metadata.get(k)
        if metadata is None:
            # No deserializer, which should only happen if state is
            # gotten from a reconnecting browser and the script is
            # trying to access it. Pretend it doesn't exist.
            raise KeyError(k)
        deserialized = metadata.deserializer(unpack_widget_state_value(wstate.value))
        self.cache_value(k, deserialized, wstate.value)
        return deserialized

    def __setitem__(self, k: str, v: WState) -> None:
        self.states[k] = v

    def __delitem__(self, k: str) -> None:
        del self.states[k]

    def __len__(self) -> int:
        return len(self.states)

    def __iter__(self) -> Iterator[str]:
        # For this and many other methods, we can't simply delegate to the
        # states field, because we need to invoke `__getitem__` for any
        # values, to handle deserialization and unwrapping of values.
        yield from self.states

    def keys(self) -> KeysView[str]:
        return KeysView(self.states)

    def items(self) -> set[tuple[str, Any]]:  # type: ignore[override] # ty: ignore[incompatible-method-override]
        return {(k, self[k]) for k in self}

    def values(self) -> set[Any]:  # type: ignore[override] # ty: ignore[incompatible-method-override]
        return {self[wid] for wid in self}

    def update(self, other: WStates) -> None:  # type: ignore[override] # ty: ignore[incompatible-method-override]
        """Copy all widget values, metadata, and rendered IDs from 'other' into
        this mapping, overwriting any data in this mapping that's also present
        in 'other'.
        """
        self.states.update(other.states)
        self.widget_metadata.update(other.widget_metadata)
        self.rendered_ids.update(other.rendered_ids)

    def clear(self) -> None:
        """Forget every widget value, keeping the metadata.

        ``MutableMapping.clear`` reads each value before deleting it, and stops
        at the first one that has no metadata, so it would keep the rest.
        """
        self.states.clear()

    def set_widget_from_proto(self, widget_state: WidgetStateProto) -> None:
        """Set a widget's serialized value, overwriting any existing value it has."""
        self[widget_state.id] = Serialized(widget_state)

    def set_from_value(self, k: str, v: Any) -> None:
        """Set a widget's deserialized value, overwriting any existing value it has."""
        self[k] = Value(v)

    def cache_value(
        self, widget_id: str, value: Any, wire_proto: WidgetStateProto
    ) -> None:
        """Replace a client value with its deserialized form.

        Records the field the value arrived in so serializing it again writes to
        that field (such as a Components v1 value's ``bytes_value``). For label
        fields, also keeps a copy of the proto so ``register_widget`` compares
        against the exact labels the client sent.
        """
        wire_field = wire_proto.WhichOneof("value")
        metadata = self.widget_metadata.get(widget_id)
        # Retain ``string_value`` only for option widgets so large payloads
        # such as ``st.data_editor`` or ``st.text_area`` are not copied.
        keep_wire_proto = wire_field in _INCOMING_WIRE_LABEL_FIELDS or (
            wire_field == "string_value"
            and metadata is not None
            and metadata.formatted_options is not None
        )
        # Copy the small label proto so retaining it does not pin the parent
        # BackMsg's upb protobuf arena (and unrelated large payloads) in memory.
        kept_proto: WidgetStateProto | None = None
        if keep_wire_proto:
            kept_proto = WidgetStateProto()
            kept_proto.CopyFrom(wire_proto)
        self.states[widget_id] = Value(value, wire_field, kept_proto)

    def drop(self, widget_id: str) -> None:
        """Forget a widget's value in this mapping, if it has one."""
        self.states.pop(widget_id, None)

    def set_widget_metadata(self, widget_meta: WidgetMetadata[Any]) -> None:
        """Set a widget's metadata, overwriting any existing metadata it has."""
        self.widget_metadata[widget_meta.id] = widget_meta

    def remove_stale_widgets(
        self,
        active_widget_ids: frozenset[str],
        fragment_ids_this_run: list[str] | None,
    ) -> None:
        """Remove widget state for stale widgets."""
        self.states = {
            k: v
            for k, v in self.states.items()
            if not _is_stale_widget(
                self.widget_metadata.get(k),
                active_widget_ids,
                fragment_ids_this_run,
            )
        }

    def get_serialized(self, k: str) -> WidgetStateProto | None:
        """Get the serialized value of the widget with the given id.

        If the widget doesn't exist, return None. If the widget exists but
        is not in serialized form, it will be serialized first.
        """

        item = self.states.get(k)
        if item is None:
            # No such widget: return None.
            return None

        if isinstance(item, Serialized):
            # Widget value is serialized: return it directly.
            return item.value

        # Widget value is not serialized: serialize it first!
        metadata = self.widget_metadata.get(k)
        if metadata is None:
            # We're missing the widget's metadata. (Can this happen?)
            return None

        # A Components v1 value goes back to the field it arrived in, such as
        # bytes_value, which the registered json_value could not hold.
        return pack_widget_state_value(
            k, item.wire_field or metadata.value_type, metadata.serializer(item.value)
        )

    def get_incoming_serialized(self, k: str) -> WidgetStateProto | None:
        """Return the client's incoming wire proto when cached, else serialize."""
        item = self.states.get(k)
        if isinstance(item, Value) and item.wire_proto is not None:
            return item.wire_proto
        return self.get_serialized(k)

    def as_widget_states(self) -> list[WidgetStateProto]:
        """Return a list of serialized widget values for each widget with a value."""
        return [
            s
            for widget_id in self.states
            if (s := self.get_serialized(widget_id)) is not None
        ]

    def call_callback(self, widget_id: str) -> None:
        """Call the given widget's callback and return the callback's
        return value. If the widget has no callback, return None.

        If the widget doesn't exist, raise an Exception.
        """
        metadata = self.widget_metadata.get(widget_id)

        if metadata is None:
            raise RuntimeError(f"Widget {widget_id} not found.")

        callback = metadata.callback
        if callback is None:
            return

        args = metadata.callback_args or ()
        kwargs = metadata.callback_kwargs or {}

        with ThreadState.scoped(
            run_location=RunLocation.CALLBACK,
            fragment_id=metadata.fragment_id,
        ):
            callback(*args, **kwargs)


def _missing_key_error_message(key: str) -> str:
    return (
        f'st.session_state has no key "{key}". Did you forget to initialize it? '
        f"More info: https://docs.streamlit.io/develop/concepts/architecture/session-state#initialization"
    )


@dataclass(slots=True)
class KeyIdMapper:
    """A mapping of user-provided keys to element IDs.
    It also maps element IDs to user-provided keys so that this reverse mapping
    does not have to be computed ad-hoc.
    All built-in dict-operations such as setting and deleting expect the key as the
    argument, not the element ID.
    """

    _key_id_mapping: dict[str, str] = field(default_factory=dict)
    _id_key_mapping: dict[str, str] = field(default_factory=dict)
    # Keep only reverse mappings that do not match the current forward ID.
    _previous_ids_by_key: dict[str, set[str]] = field(
        default_factory=dict, init=False, repr=False
    )

    def __post_init__(self) -> None:
        self._rebuild_previous_ids()

    def __contains__(self, key: str) -> bool:
        return key in self._key_id_mapping

    def __setitem__(self, key: str, widget_id: str) -> None:
        previous_id = self._key_id_mapping.get(key)
        previous_key = self._id_key_mapping.get(widget_id)
        if previous_id == widget_id and previous_key == key:
            return

        self._key_id_mapping[key] = widget_id
        if previous_id is not None and self._id_key_mapping.get(previous_id) == key:
            self._previous_ids_by_key.setdefault(key, set()).add(previous_id)
        if previous_key is not None:
            self._discard_previous_id(previous_key, widget_id)
        self._id_key_mapping[widget_id] = key

    def __delitem__(self, key: str) -> None:
        self.delete(key)

    @property
    def id_key_mapping(self) -> dict[str, str]:
        return self._id_key_mapping

    def set_key_id_mapping(self, key_id_mapping: dict[str, str]) -> None:
        self._key_id_mapping = key_id_mapping
        self._id_key_mapping = {v: k for k, v in key_id_mapping.items()}
        self._previous_ids_by_key.clear()

    def get_previous_ids(self, key: str) -> Collection[str]:
        """Return IDs that still map back to the key after a remap."""
        return self._previous_ids_by_key.get(key, ())

    def get_id_from_key(self, key: str, default: str | None = None) -> str | None:
        return self._key_id_mapping.get(key, default)

    def get_key_from_id(self, widget_id: str) -> str:
        return self._id_key_mapping[widget_id]

    def update(self, other: KeyIdMapper) -> None:
        self._key_id_mapping.update(other._key_id_mapping)
        self._id_key_mapping.update(other._id_key_mapping)
        self._rebuild_previous_ids()

    def clear(self) -> None:
        self._key_id_mapping.clear()
        self._id_key_mapping.clear()
        self._previous_ids_by_key.clear()

    def delete(self, key: str) -> None:
        widget_id = self._key_id_mapping.pop(key)
        reverse_key = self._id_key_mapping.pop(widget_id)
        self._discard_previous_id(reverse_key, widget_id)

    def _rebuild_previous_ids(self) -> None:
        self._previous_ids_by_key.clear()
        for widget_id, key in self._id_key_mapping.items():
            if self._key_id_mapping.get(key) != widget_id:
                self._previous_ids_by_key.setdefault(key, set()).add(widget_id)

    def _discard_previous_id(self, key: str, widget_id: str) -> None:
        previous_ids = self._previous_ids_by_key.get(key)
        if previous_ids is not None:
            previous_ids.discard(widget_id)
            if not previous_ids:
                del self._previous_ids_by_key[key]


@dataclass(slots=True)
class PersistedWidgetTracker:
    """Tracks persist_state bookkeeping for keyed widgets.

    "session" scope always preserves a widget's value when it stops rendering.
    "page" scope preserves it only while the user stays on the widget's page, and
    drops it on a page switch — including telling a remounted widget to ignore a
    value the frontend may resend for the reused id.

    The tracker only records policy; SessionState performs the actual value
    mutations. bind="query-params" takes precedence over "page" scope: the
    tracker is unaware of it, and the caller passes ``is_bound`` so bound widgets
    skip the drops.
    """

    # Widget id -> scope it registered with. A durable snapshot that survives the
    # rerun sequencing of a page transition.
    _scopes: dict[str, Literal["page", "session"]] = field(default_factory=dict)
    # "page" widget id -> page hash where it last registered.
    _widget_pages: dict[str, str] = field(default_factory=dict)
    # "page" user key -> origin page hash of a value preserved while unmounted.
    _value_pages: dict[str, str] = field(default_factory=dict)
    # "page" widget ids whose value was dropped on a page switch; the next
    # registration must discard a frontend-resent value and reset to the default.
    _pending_resets: set[str] = field(default_factory=set)

    def clear(self) -> None:
        self._scopes.clear()
        self._widget_pages.clear()
        self._value_pages.clear()
        self._pending_resets.clear()

    # --- Reads (also used by white-box tests) ------------------------------

    def scope_of(self, widget_id: str) -> Literal["page", "session"] | None:
        return self._scopes.get(widget_id)

    def page_of(self, widget_id: str) -> str | None:
        return self._widget_pages.get(widget_id)

    def value_page_of(self, user_key: str) -> str | None:
        return self._value_pages.get(user_key)

    def has_pending_reset(self, widget_id: str) -> bool:
        return widget_id in self._pending_resets

    def should_preserve(self, widget_id: str, current_page: str) -> bool:
        """True if a stale keyed widget's value should be carried forward."""
        scope = self._scopes.get(widget_id)
        if scope == "session":
            return True
        if scope == "page":
            return self._widget_pages.get(widget_id) == current_page
        return False

    # --- Stale-cleanup hooks -----------------------------------------------

    def note_preserved_value(
        self, widget_id: str, user_key: str, current_page: str
    ) -> None:
        """Record (or clear) the origin page for a value carried forward while
        its widget is unmounted, so a later registration on a different page can
        drop it instead of adopting it.
        """
        if self._scopes.get(widget_id) == "page":
            self._value_pages[user_key] = self._widget_pages.get(
                widget_id, current_page
            )
        else:
            self._value_pages.pop(user_key, None)

    def mark_page_switch_drops(
        self,
        current_page: str,
        user_key_for: Mapping[str, str],
        is_exempt: Callable[[str], bool],
        is_stale: Callable[[str], bool],
    ) -> list[str]:
        """Flag "page"-scoped widgets being dropped on this page switch and
        return the user keys whose preserved value the caller should drop.

        A widget qualifies when its owning page differs from the current one and
        it is stale this run. Flagging it makes its next registration discard a
        value the frontend may resend for the reused id. ``is_exempt`` skips
        widgets that must survive the switch (bound widgets, which take
        precedence over "page" scope); ``is_stale`` reports whether a widget is
        absent from the current run.
        """
        dropped_user_keys: list[str] = []
        for wid, scope in self._scopes.items():
            if scope != "page" or self._widget_pages.get(wid) == current_page:
                continue
            if is_exempt(wid) or not is_stale(wid):
                continue
            self._pending_resets.add(wid)
            user_key = user_key_for.get(wid)
            if user_key is not None:
                dropped_user_keys.append(user_key)
        return dropped_user_keys

    def prune(
        self, live_widget_ids: KeysView[str], live_value_keys: Mapping[str, Any]
    ) -> None:
        """Drop tracking for widgets/keys no longer present, preventing unbounded
        growth across long sessions.
        """
        self._scopes = {w: s for w, s in self._scopes.items() if w in live_widget_ids}
        self._widget_pages = {
            w: p for w, p in self._widget_pages.items() if w in live_widget_ids
        }
        # Origin-page records are kept only while their value is still preserved
        # under the user key in old state.
        self._value_pages = {
            k: p for k, p in self._value_pages.items() if k in live_value_keys
        }
        self._pending_resets.intersection_update(live_widget_ids)

    # --- Registration ------------------------------------------------------

    def register(
        self,
        widget_id: str,
        user_key: str,
        scope: Literal["page", "session"],
        current_page: str,
    ) -> None:
        """Record a persist_state registration: the widget's scope and, for
        "page" scope, the page it is mounting on. This is the durable snapshot
        that later runs read; "session" scope needs no page, so any stale
        page-tracking for the widget is cleared.
        """
        self._scopes[widget_id] = scope
        if scope == "page":
            self._widget_pages[widget_id] = current_page
        else:
            self._widget_pages.pop(widget_id, None)
            self._value_pages.pop(user_key, None)
            self._pending_resets.discard(widget_id)

    def take_pending_drop(
        self, widget_id: str, user_key: str, current_page: str, is_bound: bool
    ) -> bool:
        """Resolve whether a just-registered widget's stored value must be
        dropped, consuming the one-shot flags behind the decision. Call after
        register().

        Returns True when a "page"-scoped value must not survive: it belongs to a
        different page than the one the widget is mounting on, or it was flagged
        for reset after a page switch. Bound widgets are exempt (bind takes
        precedence over "page" scope) but still clear the flags so they don't
        linger. "session" scope never drops.
        """
        if self._scopes.get(widget_id) != "page":
            return False

        should_drop = False
        # A preserved "page" value carries its origin page; drop it if the widget
        # now mounts on a different page so it cannot leak across pages.
        origin_page = self._value_pages.pop(user_key, None)
        if not is_bound and origin_page is not None and origin_page != current_page:
            should_drop = True
        # The value was dropped on a page switch while this page skipped the
        # widget: discard whatever the frontend resends so it falls back to the
        # default, even back on the origin page.
        if widget_id in self._pending_resets:
            self._pending_resets.discard(widget_id)
            if not is_bound:
                should_drop = True
        return should_drop

    def untrack(self, widget_id: str, user_key: str) -> None:
        """Forget all tracking for a widget that stopped persisting."""
        self._scopes.pop(widget_id, None)
        self._widget_pages.pop(widget_id, None)
        self._value_pages.pop(user_key, None)
        self._pending_resets.discard(widget_id)


def _interaction_default_is_app_wide(ctx: ScriptRunContext | None) -> bool:
    """Whether the interaction's default rerun covers the whole app, not one fragment.

    A fragment is running (``ctx.fragment_ids_this_run`` is non-empty) exactly when the
    interacting widget lives inside it, and such a widget defaults to rerunning only
    that fragment. With no context, assume app-wide.
    """
    return not (ctx and ctx.fragment_ids_this_run)


def _navigation_is_pending(
    pending_reruns: list[RerunData], ctx: ScriptRunContext | None
) -> bool:
    """Whether any pending request runs a page other than the one running now.

    Only ``st.switch_page()`` builds such a request from a callback. With no context
    there is no current page to compare against, so nothing counts as navigation.
    """
    return ctx is not None and any(
        rerun_data.page_script_hash != ctx.page_script_hash
        for rerun_data in pending_reruns
    )


@dataclass(slots=True)
class _CallbackRerunVotes:
    """What the callbacks of one interaction asked for, collected during dispatch.

    ``SessionState._call_callbacks`` reads this once every callback has run, to queue
    the requests and decide the interaction's rerun scope.
    """

    # A callback requested specific fragment targets (non-empty fragment_id_queue),
    # whether via scope="fragment" or a keyed scope like scope="charts".
    requested_targeted: bool = False
    # A callback explicitly expects the interaction's default rerun: it returned
    # normally or called plain st.rerun().
    wants_interaction_default: bool = False
    # Requests raised by st.rerun(), in call order, held until the last callback returns.
    pending_reruns: list[RerunData] = field(default_factory=list)


@dataclass(slots=True)
class SessionState:
    """SessionState allows users to store values that persist between app
    reruns.

    Example
    -------
    >>> if "num_script_runs" not in st.session_state:
    ...     st.session_state.num_script_runs = 0
    >>> st.session_state.num_script_runs += 1
    >>> st.write(st.session_state.num_script_runs)  # writes 1

    The next time your script runs, the value of
    st.session_state.num_script_runs will be preserved.
    >>> st.session_state.num_script_runs += 1
    >>> st.write(st.session_state.num_script_runs)  # writes 2
    """

    # All the values from previous script runs, squished together to save memory
    _old_state: dict[str, Any] = field(default_factory=dict)

    # Values set in session state during the current script run, possibly for
    # setting a widget's value. Keyed by a user provided string.
    _new_session_state: dict[str, Any] = field(default_factory=dict)

    # Widget values from the frontend, usually one changing prompted the script rerun
    _new_widget_state: WStates = field(default_factory=WStates)

    # Keys used for widgets will be eagerly converted to the matching element id
    _key_id_mapper: KeyIdMapper = field(default_factory=KeyIdMapper)

    # query params are stored in session state because query params will be tied with
    # widget state at one point.
    query_params: QueryParams = field(default_factory=QueryParams)

    # Widget IDs that have registered with bind="query-params". This is a
    # durable bound-intent snapshot that survives MPA page-transition
    # sequencing where bindings and current-run metadata may already be gone by
    # stale-widget cleanup time.
    _query_param_bound_widget_ids: set[str] = field(default_factory=set)

    # All persist_state bookkeeping (both scopes) lives here. Like
    # _query_param_bound_widget_ids, it is a durable snapshot that survives the
    # rerun sequencing of a page transition.
    _persist_tracker: PersistedWidgetTracker = field(
        default_factory=PersistedWidgetTracker
    )

    # Preserve fresh browser state through callback dispatch so a targeted rerun can
    # replay consumed triggers whenever it preempts this body. Cleared after callbacks.
    _current_interaction_widget_states: WidgetStatesProto | None = field(
        default=None, repr=False
    )

    # Widgets whose client value was refused and whose browser still shows it.
    # The widget's next registration tells the browser the server's value.
    _pending_resync: set[str] = field(default_factory=set)

    # Client values and triggers for widgets this session never registered,
    # such as the widget map a browser resends to a new session. Each is
    # checked when its widget registers in this run.
    _unregistered_client_ids: set[str] = field(default_factory=set)

    # Widgets whose refused value was already logged at warning level, so each
    # one is logged once per session. Only IDs with metadata are checked, so a
    # client cannot grow it with made-up IDs.
    _warned_widget_ids: set[str] = field(default_factory=set)

    # User keys that widget callbacks set before the script body of this run.
    # check_session_state_rules skips its duplicate-value warning for these keys,
    # because setting a key from a callback is the supported way to reset a widget.
    _keys_set_by_callbacks: frozenset[str] = field(default_factory=frozenset)

    def __repr__(self) -> str:
        return util.repr_(self)

    # is it possible for a value to get through this without being deserialized?
    def _compact_state(self) -> None:
        """Copy all current session_state and widget_state values into our
        _old_state dict, and then clear our current session_state and
        widget_state.
        """
        for key_or_wid in self:
            try:
                self._old_state[key_or_wid] = self[key_or_wid]
            except KeyError:
                # handle key errors from widget state not having metadata gracefully
                # https://github.com/streamlit/streamlit/issues/7206
                pass
        self._new_session_state.clear()
        self._new_widget_state.clear()

    def clear(self) -> None:
        """Reset self completely, clearing all current and old values."""
        self._old_state.clear()
        self._new_session_state.clear()
        self._keys_set_by_callbacks = frozenset()
        self._new_widget_state.clear()
        self._key_id_mapper.clear()
        self._query_param_bound_widget_ids.clear()
        self._persist_tracker.clear()
        self._pending_resync.clear()
        self._unregistered_client_ids.clear()
        self._warned_widget_ids.clear()

    @property
    def filtered_state(self) -> dict[str, Any]:
        """The combined session and widget state, excluding keyless widgets and internal widgets."""

        wid_key_map = self._key_id_mapper.id_key_mapping

        state: dict[str, Any] = {}

        # We can't write `for k, v in self.items()` here because doing so will
        # run into a `KeyError` if widget metadata has been cleared (which
        # happens when the streamlit server restarted or the cache was cleared),
        # then we receive a widget's state from a browser.
        for k in self._keys():
            if not is_element_id(k) and not _is_internal_key(k):
                state[k] = self[k]
            elif is_keyed_element_id(k) and not _is_internal_key(k):
                try:
                    key = wid_key_map[k]
                    # Value returned by __getitem__ is already presented.
                    state[key] = self[k]
                except KeyError:
                    # Widget id no longer maps to a key, it is a not yet
                    # cleared value in old state for a reset widget
                    pass

        return state

    def get_filtered_value(self, key: str) -> Any:
        """Read one visible key or return ``MISSING_SESSION_STATE_VALUE``."""
        previous_ids = self._key_id_mapper.get_previous_ids(key)
        if previous_ids and (
            len(previous_ids)
            > len(self._old_state)
            + len(self._new_widget_state.states)
            + len(self._new_session_state)
            or any(
                (
                    previous_id in self._old_state
                    or previous_id in self._new_widget_state.states
                    or previous_id in self._new_session_state
                )
                and is_keyed_element_id(previous_id)
                and not _is_internal_key(previous_id)
                for previous_id in previous_ids
            )
        ):
            # Preserve the snapshot's choice when older IDs still have state.
            # Use the snapshot if checking every old ID would cost more.
            return self.filtered_state.get(key, MISSING_SESSION_STATE_VALUE)

        widget_id = self._get_widget_id(key)
        if _is_internal_key(widget_id):
            return MISSING_SESSION_STATE_VALUE
        if widget_id == key:
            if is_element_id(key):
                return MISSING_SESSION_STATE_VALUE
        elif (
            not is_keyed_element_id(widget_id)
            or self._key_id_mapper.id_key_mapping.get(widget_id) != key
        ):
            return MISSING_SESSION_STATE_VALUE

        try:
            value = self._getitem(widget_id, key)
        except KeyError:
            return MISSING_SESSION_STATE_VALUE
        return apply_presenter(self, widget_id, value)

    def _keys(self) -> set[str]:
        """All keys active in Session State, with widget keys converted
        to widget ids when one is known. (This includes autogenerated keys
        for widgets that don't have user_keys defined, and which aren't
        exposed to user code).
        """
        old_keys = {self._get_widget_id(k) for k in self._old_state}
        new_widget_keys = set(self._new_widget_state.keys())
        new_session_state_keys = {
            self._get_widget_id(k) for k in self._new_session_state
        }
        return old_keys | new_widget_keys | new_session_state_keys

    def is_new_state_value(self, user_key: str) -> bool:
        """True if a value with the given key is in the current session state."""
        return user_key in self._new_session_state

    def was_set_by_callback(self, user_key: str) -> bool:
        """True if a widget callback set the key before the script body of this run."""
        return user_key in self._keys_set_by_callbacks

    def reset_state_value(self, user_key: str, value: Any | None) -> None:
        """Reset a new session state value to a given value
        without triggering the "state value cannot be modified" error.

        Widgets call this after registration, for example when this run's
        options no longer hold their value. A disabled bound widget's parameter
        was corrected to the value held before the reset, so it is corrected
        again to ``value``.
        """
        self._new_session_state[user_key] = value
        widget_id = self._key_id_mapper.get_id_from_key(user_key)
        metadata = (
            self._new_widget_state.widget_metadata.get(widget_id)
            if widget_id is not None
            else None
        )
        if (
            metadata is not None
            and metadata.disabled
            and metadata.bind == "query-params"
            and self.query_params.has_param(user_key)
        ):
            self._correct_disabled_param(metadata, user_key, value)

    def __iter__(self) -> Iterator[Any]:
        """Return an iterator over the keys of the SessionState.
        This is a shortcut for `iter(self.keys())`.
        """
        return iter(self._keys())

    def __len__(self) -> int:
        """Return the number of items in SessionState."""
        return len(self._keys())

    def __getitem__(self, key: str) -> Any:
        wid_key_map = self._key_id_mapper.id_key_mapping
        widget_id = self._get_widget_id(key)

        if widget_id in wid_key_map and widget_id == key:
            # the "key" is a raw widget id, so get its associated user key for lookup
            key = wid_key_map[widget_id]
        try:
            base_value = self._getitem(widget_id, key)
            return (
                apply_presenter(self, widget_id, base_value)
                if widget_id is not None
                else base_value
            )
        except KeyError:
            raise KeyError(_missing_key_error_message(key))

    def _getitem(self, widget_id: str | None, user_key: str | None) -> Any:
        """Get the value of an entry in Session State, using either the
        user-provided key or a widget id as appropriate for the internal dict
        being accessed.

        At least one of the arguments must have a value.
        """
        if user_key is None and widget_id is None:  # pragma: no cover - defensive
            raise ValueError(
                "user_key and widget_id cannot both be None. This should never happen."
            )

        if user_key is not None:
            try:
                return self._new_session_state[user_key]
            except KeyError:
                pass

        if widget_id is not None:
            try:
                return self._new_widget_state[widget_id]
            except KeyError:
                pass

        # Typically, there won't be both a widget id and an associated state key in
        # old state at the same time, so the order we check is arbitrary.
        # The exception is if session state is set and then a later run has
        # a widget created, so the widget id entry should be newer.
        # The opposite case shouldn't happen, because setting the value of a widget
        # through session state will result in the next widget state reflecting that
        # value.
        if widget_id is not None:
            try:
                return self._old_state[widget_id]
            except KeyError:
                pass

        if user_key is not None:
            try:
                return self._old_state[user_key]
            except KeyError:
                pass

        # We'll never get here
        raise KeyError

    def __setitem__(self, user_key: str, value: Any) -> None:
        """Set the value of the session_state entry with the given user_key.

        If the key corresponds to a widget or form that's been instantiated
        during the current script run, raise a StreamlitWidgetAlreadyInstantiatedError
        instead.
        """
        ctx = get_script_run_ctx()

        if ctx is not None:
            widget_id = self._key_id_mapper.get_id_from_key(user_key, None)
            widget_ids = ctx.shared.widget_ids_this_run
            form_ids = ctx.shared.form_ids_this_run

            if widget_id in widget_ids or user_key in form_ids:
                if widget_id is not None and _is_internal_key(widget_id):
                    # Only a Components v2 component registers a widget under
                    # an internal ID: the aggregator of its event triggers, keyed
                    # "<component key>__events". App code never creates that
                    # widget, so the advice to assign the key first would not
                    # apply.
                    raise StreamlitValueAssignmentNotAllowedError(
                        user_key, detail="It holds the events of a custom component."
                    )
                raise StreamlitWidgetAlreadyInstantiatedError(user_key)

        self._new_session_state[user_key] = value

    def __delitem__(self, key: str) -> None:
        widget_id = self._get_widget_id(key)

        if not (key in self or widget_id in self):
            raise KeyError(_missing_key_error_message(key))

        if key in self._new_session_state:
            del self._new_session_state[key]

        if key in self._old_state:
            del self._old_state[key]

        if key in self._key_id_mapper:
            self._key_id_mapper.delete(key)

        if widget_id in self._new_widget_state:
            del self._new_widget_state[widget_id]

        if widget_id in self._old_state:
            del self._old_state[widget_id]

    def set_widgets_from_proto(self, widget_states: WidgetStatesProto) -> None:
        """Set the value of all widgets represented in the given WidgetStatesProto."""
        widget_states_size = widget_states.ByteSize()
        if widget_states_size > get_max_widget_state_size_bytes():
            raise WidgetStateSizeError(widget_states_size)

        for state in widget_states.widgets:
            self._new_widget_state.set_widget_from_proto(state)

    def on_script_will_rerun(
        self,
        fresh_widget_states: WidgetStatesProto | None,
        *,
        replay_trigger_states: WidgetStatesProto | None = None,
        replay_trigger_values: Mapping[str, Any] | None = None,
        is_history_navigation: bool = False,
    ) -> None:
        """Prepare widget state before a script rerun.

        Dispatch callbacks for fresh browser input, then overlay replay triggers whose
        callbacks already ran so the script body can still observe them.

        Parameters
        ----------
        fresh_widget_states : WidgetStatesProto | None
            Browser-provided widget states for this interaction. Changes in these
            states are eligible for callback dispatch.
        replay_trigger_states : WidgetStatesProto | None
            Active trigger states whose callbacks already ran. These are applied after
            fresh callbacks without dispatching their callbacks again.
        replay_trigger_values : Mapping[str, Any] | None
            Hydrated chat-input values for replay trigger states, keyed by widget ID.
            They preserve uploaded files and audio because chat deserialization
            consumes their records and cannot safely be repeated.
        is_history_navigation : bool
            Whether this rerun was triggered by browser back/forward. When true,
            stale widget states for query-bound widgets are ignored so the URL
            can restore their values.
        """
        self._reset_triggers()
        self._compact_state()
        self._unregistered_client_ids.clear()
        self._keys_set_by_callbacks = frozenset()
        # Kept local, not on the session, so a session state clear while a
        # callback runs cannot let a refused trigger into the replay.
        refused_widget_ids: frozenset[str] = frozenset()
        if fresh_widget_states is not None:
            if is_history_navigation:
                fresh_widget_states = self._omit_query_bound_widget_states(
                    fresh_widget_states
                )
            self.set_widgets_from_proto(fresh_widget_states)
            # Check every browser value before a callback can read it. Replayed
            # triggers were checked when they first arrived, and are overlaid
            # after the callbacks.
            changed_widget_ids, refused_widget_ids = (
                self._check_incoming_widget_states()
            )
            self._current_interaction_widget_states = fresh_widget_states
            try:
                self._call_callbacks(
                    changed_widget_ids,
                    refused_widget_ids=refused_widget_ids,
                    incoming_replay_trigger_states=replay_trigger_states,
                    incoming_replay_trigger_values=replay_trigger_values,
                )
            finally:
                self._current_interaction_widget_states = None
            # Only callbacks have written to _new_session_state since _compact_state
            # emptied it above, so every key it holds now came from a callback.
            self._keys_set_by_callbacks = frozenset(self._new_session_state)
        if replay_trigger_states is not None:
            self._overlay_replay_trigger_states(
                replay_trigger_states,
                replay_trigger_values,
                fresh_widget_states,
                refused_widget_ids=refused_widget_ids,
            )

    def _check_incoming_widget_states(self) -> tuple[tuple[str, ...], frozenset[str]]:
        """Check the client values ``set_widgets_from_proto`` just stored.

        Each value is checked against the metadata of the run that rendered its
        widget, and a change is refused for a widget the latest run that
        covered it did not render. An accepted value is cached deserialized, so
        it is not deserialized again. A refused one is dropped, so the widget
        keeps its previous value, and is logged without the value.

        A value or trigger for a widget this session never registered, as a
        browser sends to a new session after a reconnect, is left for
        ``register_widget`` to check against this run's metadata. It fires no
        callback, and it is dropped at the end of a run that does not register
        its widget.

        Returns
        -------
        changed : tuple of str
            The IDs of accepted values that changed, in the order each ID first
            appears in the message, judged on its last entry.
        refused : frozenset of str
            The IDs of refused values.
        """
        widget_state = self._new_widget_state
        metadata_by_id = widget_state.widget_metadata
        rendered_ids = widget_state.rendered_ids
        changed: list[str] = []
        refused: set[str] = set()
        # `states` holds only this message's entries. Overwriting a repeated
        # widget ID keeps its first-seen dict position with its last value, so
        # each ID is checked on its last entry. Copy before iterating because
        # refused entries are dropped in place.
        for widget_id, wstate in list(widget_state.states.items()):
            if not isinstance(wstate, Serialized):  # pragma: no cover - defensive
                continue
            state = wstate.value
            metadata = metadata_by_id.get(widget_id)
            if metadata is None:
                self._unregistered_client_ids.add(widget_id)
                continue

            is_rendered = widget_id in rendered_ids
            result = widget_checks.check_client_value(
                state,
                metadata=metadata,
                previous=self._old_state.get(widget_id),
                is_rendered=is_rendered,
            )
            violation = result.violation
            # Accept shared labels from browsers; only the agent API refuses them.
            if widget_checks.browser_refuses(violation):
                widget_state.drop(widget_id)
                refused.add(widget_id)
                widget_checks.log_violation(
                    widget_id, violation, warned=self._warned_widget_ids
                )
                # Only a rendered widget shows the browser a value to correct,
                # and a trigger resets anyway.
                if is_rendered and metadata.value_type not in _TRIGGER_PROTO_FIELDS:
                    self._pending_resync.add(widget_id)
                continue
            widget_state.cache_value(widget_id, result.value, state)
            if result.changed:
                changed.append(widget_id)
        return tuple(changed), frozenset(refused)

    def _call_callbacks(
        self,
        changed_widget_ids: Sequence[str],
        *,
        refused_widget_ids: frozenset[str] = frozenset(),
        incoming_replay_trigger_states: WidgetStatesProto | None = None,
        incoming_replay_trigger_values: Mapping[str, Any] | None = None,
    ) -> None:
        """Run changed-widget callbacks, collect rerun votes, and submit reruns atomically.

        ``changed_widget_ids`` are the accepted client values that changed, in
        the order each ID first appears in the message. Single callbacks run in
        that order. The multi-callback widgets then dispatch on every stored
        value, including one a single callback set.
        ``refused_widget_ids`` are the values the boundary check refused, which
        replay capture leaves out.
        """
        votes = _CallbackRerunVotes()
        # Copied before any callback runs, because a session state clear or a
        # widget registering in a callback removes IDs from the set.
        unregistered_widget_ids = frozenset(self._unregistered_client_ids)

        # Changed widgets, split by which dispatch path (if any) will handle them.
        # A disabled widget's value never gets here: the boundary check refused it.
        changed_widget_ids_for_single_callback: list[str] = []

        for wid in changed_widget_ids:
            metadata = self._new_widget_state.widget_metadata.get(wid)
            if metadata is None:
                continue
            if metadata.callback is not None:
                changed_widget_ids_for_single_callback.append(wid)
            # Widgets with neither `callback` nor `callbacks` (e.g. form fields)
            # are skipped: their values are already in session state and they do
            # not influence rerun scope.  Widgets with `callbacks` are handled by
            # Path 2 below.

        # Path 1: single callback.
        for wid in changed_widget_ids_for_single_callback:
            self._run_callback_and_record_rerun(
                votes,
                functools.partial(self._new_widget_state.call_callback, wid),
            )

        # Path 2: multiple callbacks. Read after Path 1, because a single
        # callback can set a Components v2 state through st.session_state, and
        # that change runs the state key's callback. A refused value was
        # dropped, so it is not here.
        for wid in list(self._new_widget_state.states.keys()):
            metadata = self._new_widget_state.widget_metadata.get(wid)
            if metadata is None or metadata.callbacks is None:
                continue

            args = metadata.callback_args or ()
            kwargs = metadata.callback_kwargs or {}

            # 1) Trigger dispatch: bool + JSON trigger aggregator
            self._dispatch_trigger_callbacks(votes, wid, metadata, args, kwargs)

            # 2) JSON value change dispatch
            if metadata.value_type == "json_value":
                self._dispatch_json_change_callbacks(votes, wid, metadata, args, kwargs)

        ctx = get_script_run_ctx()

        # Queue the callbacks' reruns only now that every callback has run. Queued
        # mid-dispatch, the next callback's first st.* call would pick the request up
        # at a yield point and raise; _run_callback_and_record_rerun cannot tell that
        # from the callback's own st.rerun(), so it would swallow it and that callback
        # would die.
        #
        # No try/finally: if a callback raised, the interaction errored and queueing a
        # rerun anyway would clear the exception element on the next SCRIPT_STARTED.
        rerun_batch: list[RerunData] = []
        if ctx and ctx.script_requests:
            # Queue a navigating request last: request_rerun takes page_script_hash
            # (and query_string) from the newest request, so an st.rerun() coalesced
            # after an st.switch_page() would point the rerun back at the page the
            # user asked to leave.
            current_page = ctx.page_script_hash
            rerun_batch.extend(
                sorted(
                    votes.pending_reruns,
                    key=lambda data: data.page_script_hash != current_page,
                )
            )

        if (
            votes.requested_targeted
            and votes.wants_interaction_default
            and ctx
            and ctx.script_requests
            and _interaction_default_is_app_wide(ctx)
            and not _navigation_is_pending(votes.pending_reruns, ctx)
        ):
            # An app-wide default trumps the targeted requests, so queue it explicitly:
            # the callbacks that returned normally raised nothing, so no request in
            # pending_reruns stands for them, and this run's body is about to be
            # preempted before it can serve as their rerun.
            #
            # A pending navigation already reruns the whole app, so this request would
            # add nothing but its own page — the one being navigated away from.
            rerun_batch.append(self._build_full_app_rerun(ctx))

        if ctx and ctx.script_requests and rerun_batch:
            replay_trigger_states = incoming_replay_trigger_states
            replay_trigger_values = incoming_replay_trigger_values
            # Include current-interaction triggers only for targeted reruns: they
            # preempt this body, whose follow-up reset would lose dispatched triggers.
            # Attach replay only to the first batch item; _request_rerun_locked unions
            # it while folding the batch.
            if votes.requested_targeted:
                # A refused trigger is left out, or it would come back unchecked
                # in the next run. So is a trigger for a widget this session never
                # registered: it is checked when its widget registers, and a
                # replay skips that check.
                current_replay_trigger_states = (
                    self._filter_active_trigger_widget_states(
                        self._current_interaction_widget_states,
                        exclude=refused_widget_ids | unregistered_widget_ids,
                    )
                )
                current_replay_trigger_values = self._capture_replay_trigger_values(
                    current_replay_trigger_states
                )
                coalesced_replay_states = _coalesce_replay_trigger_states(
                    replay_trigger_states,
                    current_replay_trigger_states,
                )
                replay_trigger_values = _coalesce_replay_trigger_values(
                    new_states=current_replay_trigger_states,
                    old_values=replay_trigger_values,
                    new_values=current_replay_trigger_values,
                    coalesced_states=coalesced_replay_states,
                )
                replay_trigger_states = coalesced_replay_states
            if replay_trigger_states is not None:
                coalesced_replay_states = _coalesce_replay_trigger_states(
                    rerun_batch[0].replay_trigger_states,
                    replay_trigger_states,
                )
                rerun_batch[0] = replace(
                    rerun_batch[0],
                    replay_trigger_states=coalesced_replay_states,
                    replay_trigger_values=_coalesce_replay_trigger_values(
                        new_states=replay_trigger_states,
                        old_values=rerun_batch[0].replay_trigger_values,
                        new_values=replay_trigger_values,
                        coalesced_states=coalesced_replay_states,
                    ),
                )
            ctx.script_requests.request_rerun_batch(rerun_batch)

    def _execute_widget_callback(
        self,
        votes: _CallbackRerunVotes,
        callback_fn: WidgetCallback,
        cb_metadata: WidgetMetadata[Any],
        cb_args: WidgetArgs,
        cb_kwargs: dict[str, Any],
    ) -> None:
        """Run a widget callback with ``run_location=CALLBACK`` and the widget's ``fragment_id``."""

        def run() -> None:
            with ThreadState.scoped(
                run_location=RunLocation.CALLBACK,
                fragment_id=cb_metadata.fragment_id,
            ):
                callback_fn(*cb_args, **cb_kwargs)

        self._run_callback_and_record_rerun(votes, run)

    def _run_callback_and_record_rerun(
        self, votes: _CallbackRerunVotes, run: Callable[[], None]
    ) -> None:
        """Run one widget callback and record what it asked for on ``votes``.

        ``st.rerun()`` interrupts the callback with a ``RerunException``. Every such
        request lands in ``votes.pending_reruns``, which ``_call_callbacks`` queues once
        the last callback has run (see the comment there for why it waits), and the
        callback's rerun scope is recorded as:

        - a targeted rerun (non-empty ``fragment_id_queue``) → ``requested_targeted``
        - a plain ``st.rerun()``, or a normal return → ``wants_interaction_default``
        """
        from streamlit.runtime.scriptrunner import RerunException

        try:
            run()
        except RerunException as e:
            rerun_data = e.rerun_data
            if rerun_data.fragment_id_queue:
                votes.requested_targeted = True
            else:
                votes.wants_interaction_default = True
            votes.pending_reruns.append(rerun_data)
        else:
            votes.wants_interaction_default = True

    def _build_full_app_rerun(self, ctx: ScriptRunContext) -> RerunData:
        """Build the full-app escalation entry for a mixed main-script rerun batch.

        This entry carries no widget state. Trigger replay is attached separately to
        ``rerun_batch[0]`` and folded by ``request_rerun_batch``.
        """
        from streamlit.runtime.scriptrunner import RerunData

        return RerunData(
            query_string=ctx.query_string,
            page_script_hash=ctx.page_script_hash,
            widget_states=None,
            cached_message_hashes=ctx.cached_message_hashes,
            context_info=ctx.context_info,
        )

    def _omit_query_bound_widget_states(
        self, widget_states: WidgetStatesProto
    ) -> WidgetStatesProto:
        """Drop query-bound widgets so browser history can restore them from the URL.

        Omitting them before callback dispatch means their ``on_change`` handlers
        do not run on back/forward. ``register_widget`` re-seeds the values from
        the URL, matching initial page load.
        """
        if not self._query_param_bound_widget_ids:
            return widget_states

        filtered = WidgetStatesProto()
        for widget in widget_states.widgets:
            if widget.id not in self._query_param_bound_widget_ids:
                filtered.widgets.append(widget)
        return filtered

    def _filter_active_trigger_widget_states(
        self,
        widget_states: WidgetStatesProto | None,
        *,
        exclude: frozenset[str] = frozenset(),
    ) -> WidgetStatesProto | None:
        """Return only active trigger entries from ``widget_states``.

        Inactive triggers need not be replayed, and non-trigger values already persist
        in session state; replaying either could overwrite callback mutations.

        A repeated ID is judged on its last entry, as session state stores it, and
        IDs in ``exclude`` are left out.
        """
        if widget_states is None:
            return None

        latest = {widget.id: widget for widget in widget_states.widgets}
        filtered = WidgetStatesProto()
        for widget_id, widget in latest.items():
            if widget_id not in exclude and _has_active_trigger_value(widget):
                filtered.widgets.append(widget)
        return filtered if filtered.widgets else None

    def _overlay_replay_trigger_states(
        self,
        replay_trigger_states: WidgetStatesProto,
        replay_trigger_values: Mapping[str, Any] | None,
        fresh_widget_states: WidgetStatesProto | None,
        *,
        refused_widget_ids: frozenset[str] = frozenset(),
    ) -> None:
        """Apply replay triggers without replacing an active fresh trigger.

        A fresh trigger the boundary check refused, listed in
        ``refused_widget_ids``, does not count, so it cannot block a replay that
        was checked when it first arrived.
        """
        active_fresh_states = self._filter_active_trigger_widget_states(
            fresh_widget_states, exclude=refused_widget_ids
        )
        active_fresh_ids = (
            {widget.id for widget in active_fresh_states.widgets}
            if active_fresh_states is not None
            else set()
        )
        for widget in replay_trigger_states.widgets:
            if widget.id in active_fresh_ids or not _has_active_trigger_value(widget):
                continue
            if replay_trigger_values is not None and widget.id in replay_trigger_values:
                self._new_widget_state.set_from_value(
                    widget.id, replay_trigger_values[widget.id]
                )
            else:
                self._new_widget_state.set_widget_from_proto(widget)

    def _capture_replay_trigger_values(
        self, replay_trigger_states: WidgetStatesProto | None
    ) -> Mapping[str, Any] | None:
        """Snapshot hydrated chat inputs whose uploaded files were consumed."""
        if replay_trigger_states is None:
            return None

        values: dict[str, Any] = {}
        for widget in replay_trigger_states.widgets:
            if widget.WhichOneof("value") != "chat_input_value":
                continue
            state = self._new_widget_state.states.get(widget.id)
            if isinstance(state, Value) and state.value is not None:
                values[widget.id] = state.value
        return values or None

    def _dispatch_trigger_callbacks(
        self,
        votes: _CallbackRerunVotes,
        wid: str,
        metadata: WidgetMetadata[Any],
        args: WidgetArgs,
        kwargs: dict[str, Any],
    ) -> None:
        """Dispatch trigger-style callbacks for a widget.

        Handles the JSON trigger aggregator. The JSON payload may be a single
        event dict or a list of event dicts; each event must contain an
        ``"event"`` field that maps to the corresponding callback name in
        ``metadata.callbacks``.

        Parameters
        ----------
        votes : _CallbackRerunVotes
            Accumulator that each dispatched callback records its rerun request on.
        wid : str
            The widget ID.
        metadata : WidgetMetadata[Any]
            Metadata for the widget, including registered callbacks.
        args : WidgetArgs
            Positional arguments forwarded to the callback.
        kwargs : dict[str, Any]
            Keyword arguments forwarded to the callback.

        Examples
        --------
        A component with a "submit" callback:

        >>> metadata.callbacks = {"submit": on_submit}

        The frontend can send a single event payload:

        >>> {"event": "submit", "value": "payload"}

        Or a list of event payloads to be processed in order:

        >>> [{"event": "edit", ...}, {"event": "submit", ...}]
        """
        widget_proto_state = self._new_widget_state.get_serialized(wid)
        if not widget_proto_state:
            return

        # JSON trigger aggregator: value is deserialized by metadata.deserializer
        if widget_proto_state.json_trigger_value:
            try:
                deserialized = self._new_widget_state[wid]
            except KeyError:
                deserialized = None

            payloads: list[object]
            if isinstance(deserialized, list):
                payloads = deserialized
            else:
                payloads = [deserialized]

            for payload in payloads:
                if isinstance(payload, dict):
                    event_name = cast("Mapping[str, object]", payload).get("event")
                    if isinstance(event_name, str) and metadata.callbacks:
                        cb = metadata.callbacks.get(event_name)
                        if cb is not None:
                            self._execute_widget_callback(
                                votes, cb, metadata, args, kwargs
                            )

    def _dispatch_json_change_callbacks(
        self,
        votes: _CallbackRerunVotes,
        wid: str,
        metadata: WidgetMetadata[Any],
        args: WidgetArgs,
        kwargs: dict[str, Any],
    ) -> None:
        """Dispatch change callbacks for JSON-valued widgets.

        Computes a shallow diff between the new and old JSON maps and invokes
        callbacks for keys that changed or were added/removed.

        Parameters
        ----------
        votes : _CallbackRerunVotes
            Accumulator that each dispatched callback records its rerun request on.
        wid : str
            The widget ID.
        metadata : WidgetMetadata[Any]
            Metadata for the widget, including registered callbacks.
        args : WidgetArgs
            Positional arguments forwarded to the callback.
        kwargs : dict[str, Any]
            Keyword arguments forwarded to the callback.
        """
        if not metadata.callbacks:
            return

        try:
            new_val = self._new_widget_state.get(wid)
        except KeyError:  # pragma: no cover - defensive, Mapping.get returns None
            new_val = None
        old_val = self._old_state.get(wid)

        def unwrap(obj: object) -> dict[str, object]:
            if not isinstance(obj, dict):
                return {}

            obj = cast("dict[str, Any]", obj)
            if set(obj.keys()) == {"value"}:
                value = obj.get("value")
                if isinstance(value, dict):
                    return dict(value)  # shallow copy

            return dict(obj)

        new_map = unwrap(new_val)
        old_map = unwrap(old_val)

        if new_map or old_map:
            all_keys = new_map.keys() | old_map.keys()
            changed_keys = {k for k in all_keys if old_map.get(k) != new_map.get(k)}

            for key in changed_keys:
                cb = metadata.callbacks.get(key)
                if cb is not None:
                    self._execute_widget_callback(votes, cb, metadata, args, kwargs)

    def on_script_finished(
        self,
        widget_ids_this_run: frozenset[str],
        *,
        remove_stale_widgets: bool = True,
    ) -> None:
        """Called by ScriptRunner when a script run ends, whether or not its body ran.
        Updates widgets to prepare for the next script run.

        Parameters
        ----------
        widget_ids_this_run: frozenset[str]
            The IDs of the widgets that were accessed during the script
            run. Any widget state whose ID does *not* appear in this set
            is considered "stale" and will be removed.
        remove_stale_widgets: bool
            Whether to drop stale widget state. Pass False when
            ``widget_ids_this_run`` is incomplete:

            - the body never ran, or
            - ``st.rerun()`` interrupted the run before later widgets registered.

            The next completed run removes stale widgets instead. SessionState
            still resets triggers either way, so a fired callback's event is
            never delivered twice.
        """
        self._reset_triggers()
        if remove_stale_widgets:
            self._remove_stale_widgets(widget_ids_this_run)

    def _reset_triggers(self) -> None:
        """Set all trigger values in our state dictionary to False."""
        for state_id in self._new_widget_state:
            metadata = self._new_widget_state.widget_metadata.get(state_id)
            if metadata is not None and metadata.value_type in _TRIGGER_PROTO_FIELDS:
                if metadata.value_type == "trigger_value":
                    self._new_widget_state[state_id] = Value(False)
                else:
                    self._new_widget_state[state_id] = Value(None)

        for state_id in self._old_state:
            metadata = self._new_widget_state.widget_metadata.get(state_id)
            if metadata is not None and metadata.value_type in _TRIGGER_PROTO_FIELDS:
                if metadata.value_type == "trigger_value":
                    self._old_state[state_id] = False
                else:
                    self._old_state[state_id] = None

    def _remove_stale_widgets(self, active_widget_ids: frozenset[str]) -> None:
        """Remove widget state for widgets whose ids aren't in `active_widget_ids`."""
        ctx = get_script_run_ctx()
        if ctx is None:
            return

        # Before any cleanup, capture the current value for bound stale widgets.
        # The most recent value may live in _new_widget_state (e.g. from
        # set_widgets_from_proto after a user interaction) rather than _old_state
        # (which holds the value from the previous compaction).  We must read it
        # through the full lookup chain before _new_widget_state is cleaned.
        wid_key_map = self._key_id_mapper.id_key_mapping

        def _should_preserve(widget_id: str) -> bool:
            """True if a stale keyed widget's value should be carried forward."""
            return (
                widget_id in self._query_param_bound_widget_ids
                or self._persist_tracker.should_preserve(
                    widget_id, ctx.page_script_hash
                )
            )

        preserved_by_key: dict[str, Any] = {}
        for key in self._old_state:
            if (
                is_element_id(key)
                and _should_preserve(key)
                and key in wid_key_map
                and _is_stale_widget(
                    self._new_widget_state.widget_metadata.get(key),
                    active_widget_ids,
                    ctx.fragment_ids_this_run,
                )
            ):
                user_key = wid_key_map[key]
                try:
                    preserved_by_key[user_key] = self._getitem(key, user_key)
                except KeyError:  # pragma: no cover - defensive, key is in _old_state
                    preserved_by_key[user_key] = self._old_state[key]
                self._persist_tracker.note_preserved_value(
                    key, user_key, ctx.page_script_hash
                )

        # A "page"-scoped value must not outlive a page switch. The widget may
        # never re-register on the new page (that page might not render it), so
        # we can't rely on the registration-time reset — drop any value left
        # under its user key now, or it stays readable via st.session_state.
        # (A set made this run lives in _new_session_state and is left untouched.)
        for user_key in self._persist_tracker.mark_page_switch_drops(
            ctx.page_script_hash,
            wid_key_map,
            is_exempt=lambda wid: wid in self._query_param_bound_widget_ids,
            is_stale=lambda wid: _is_stale_widget(
                self._new_widget_state.widget_metadata.get(wid),
                active_widget_ids,
                ctx.fragment_ids_this_run,
            ),
        ):
            self._old_state.pop(user_key, None)

        self._new_widget_state.remove_stale_widgets(
            active_widget_ids,
            ctx.fragment_ids_this_run,
        )
        self.prune_rendered_widgets(active_widget_ids)

        # Remove entries from _old_state corresponding to stale widgets.
        self._old_state = {
            k: v
            for k, v in self._old_state.items()
            if (
                not is_element_id(k)
                or not _is_stale_widget(
                    self._new_widget_state.widget_metadata.get(k),
                    active_widget_ids,
                    ctx.fragment_ids_this_run,
                )
            )
        }

        # Persist/bind unmount: copy the current widget value onto the user
        # key so remount restores the last edit. This overwrites a leftover
        # pre-registration user-key entry if one exists.
        self._old_state.update(preserved_by_key)

        # A keyed widget can remount under a new element id this run (e.g. after
        # a page switch) while its user key stays the same. The value was just
        # preserved under the user key, so copy it onto the new element id —
        # otherwise the default written for that id at registration shadows it,
        # since a value stored by element id outranks one stored by user key.
        for user_key, value in preserved_by_key.items():
            active_id = self._key_id_mapper.get_id_from_key(user_key, None)
            if active_id is not None and active_id in active_widget_ids:
                self._new_widget_state.set_from_value(active_id, value)

        # Remove query param bindings and URL params for stale widgets.
        # For fragment runs, preserve widgets outside the running fragment(s).
        # Note: For MPA page transitions, query param filtering is performed
        # via populate_from_query_string() in script_runner.py before this cleanup,
        # so bindings for non-active pages are already filtered by script hash.
        self.query_params.remove_stale_bindings(
            active_widget_ids,
            ctx.fragment_ids_this_run,
            self._new_widget_state.widget_metadata,
        )

        # Keep only bound-intent entries that still have a key mapping.
        # This prevents unbounded growth across long sessions with many stale
        # widget IDs while preserving currently mapped keyed widgets.
        self._query_param_bound_widget_ids.intersection_update(wid_key_map.keys())
        self._persist_tracker.prune(wid_key_map.keys(), self._old_state)

    def prune_rendered_widgets(self, widget_ids_this_run: frozenset[str]) -> None:
        """Forget the rendered widgets that a run covered but did not register.

        A full run covers every widget, and a fragment run only its fragment's
        widgets, as ``_is_stale_widget`` decides for stale widget states. A
        fragment run also covers the widgets of the nested fragments it
        removed, whose states stay. This never adds an ID, so a client's list of
        widget IDs can only shrink the rendered set. A forgotten widget also
        stops waiting for a re-sync, because the browser removed it.

        Stale widget removal calls this, and so does the script runner when
        ``st.stop()`` or an uncaught exception ends a run, which keeps the
        widget states.

        Parameters
        ----------
        widget_ids_this_run : frozenset[str]
            The IDs of the widgets the run registered. On a page change, the
            IDs in the client's message.
        """
        ctx = get_script_run_ctx()
        if ctx is None:
            return
        widget_state = self._new_widget_state
        fragment_ids_this_run = ctx.fragment_ids_this_run
        if fragment_ids_this_run:
            metadata_by_id = widget_state.widget_metadata
            fragment_storage = ctx.fragment_storage
            widget_state.rendered_ids = {
                widget_id
                for widget_id in widget_state.rendered_ids
                if (metadata := metadata_by_id.get(widget_id)) is not None
                and not _is_stale_widget(
                    metadata, widget_ids_this_run, fragment_ids_this_run
                )
                and not _is_in_removed_fragment(
                    metadata, widget_ids_this_run, fragment_storage
                )
            }
        else:
            # A full run covers every widget, and every rendered widget has
            # metadata, so the stale ones are those it did not register.
            widget_state.rendered_ids.intersection_update(widget_ids_this_run)
        # Only a rendered widget waits for a re-sync.
        self._pending_resync.intersection_update(widget_state.rendered_ids)

    def get_widget_metadata(self, widget_id: str) -> WidgetMetadata[Any] | None:
        """Return the latest metadata retained for a widget id, if any."""
        return self._get_widget_metadata(widget_id)

    def is_widget_rendered(self, widget_id: str) -> bool:
        """Whether the latest run that covered a widget registered it.

        Metadata outlives the widget, so it cannot answer this.
        """
        return widget_id in self._new_widget_state.rendered_ids

    def get_widget_id_from_key(self, user_key: str) -> str | None:
        """Return the element ID the widget with ``user_key`` last registered under.

        The mapping outlives the widget, like its metadata: a widget that
        stopped rendering keeps its entry until its key is reused or deleted.
        Returns ``None`` when no widget ever registered ``user_key``.
        """
        return self._key_id_mapper.get_id_from_key(user_key)

    def get_widget_value(self, widget_id: str) -> Any:
        """Return the value a widget currently holds.

        Check a value set through ``st.session_state`` first, then this run's
        widget state, then the previous run. Raises KeyError when none holds a
        value. A custom component can make ``st.session_state`` differ, because
        it builds a display value from what was stored.

        A still-serialized ``st.chat_input`` proto is read as its text (``None``
        when unset) without running the deserializer that removes uploaded files.
        """
        user_key = self._key_id_mapper.id_key_mapping.get(widget_id)
        if user_key is not None:
            try:
                return self._new_session_state[user_key]
            except KeyError:
                pass
        wstate = self._new_widget_state.states.get(widget_id)
        if (
            isinstance(wstate, Serialized)
            and wstate.value.WhichOneof("value") == "chat_input_value"
        ):
            chat_value = wstate.value.chat_input_value
            # An unset field reads back as ``""``, which is an unfired trigger.
            if not chat_value.HasField("data"):
                return None
            return chat_value.data
        return self._getitem(widget_id, user_key)

    def _get_widget_metadata(self, widget_id: str) -> WidgetMetadata[Any] | None:
        """Return the metadata for a widget id from the current widget state."""
        return self._new_widget_state.widget_metadata.get(widget_id)

    def _set_widget_metadata(self, widget_metadata: WidgetMetadata[Any]) -> None:
        """Set a widget's metadata."""
        widget_id = widget_metadata.id
        self._new_widget_state.widget_metadata[widget_id] = widget_metadata

    def get_widget_states(self) -> list[WidgetStateProto]:
        """Return a list of serialized widget values for each widget with a value."""
        return self._new_widget_state.as_widget_states()

    def _get_widget_id(self, k: str) -> str:
        """Turns a value that might be a widget id or a user provided key into
        an appropriate widget id.
        """
        # It's guaranteed that the key is a string since the default is string,
        # so we can cast it to str here:
        return cast("str", self._key_id_mapper.get_id_from_key(k, k))

    def _set_key_widget_mapping(self, widget_id: str, user_key: str) -> None:
        self._key_id_mapper[user_key] = widget_id

    def _drop_widget_value(self, widget_id: str, user_key: str) -> bool:
        """Forget any stored value for a widget, both by id and by user key.

        Returns True if a value was removed. Values set during the current run
        via ``_new_session_state`` represent the current run's intent and are
        left untouched.
        """
        removed = self._new_widget_state.states.pop(widget_id, None) is not None
        removed = self._old_state.pop(widget_id, None) is not None or removed
        removed = self._old_state.pop(user_key, None) is not None or removed
        return removed

    def register_widget(
        self, metadata: WidgetMetadata[T], user_key: str | None
    ) -> RegisterWidgetResult[T]:
        """Register a widget with the SessionState.

        Returns
        -------
        RegisterWidgetResult[T]
            Contains the widget's current value, and a bool that will be True
            if the frontend needs to be updated with the current value.
        """
        widget_id = metadata.id
        ctx = get_script_run_ctx()

        # Read the client's incoming labels before replacing the widget
        # metadata; if no wire value was retained, serialize with the previous
        # metadata.
        incoming_serialized_value: str | None = None
        incoming_serialized_values: list[str] | None = None
        if metadata.value_type == "string_value":
            stored_proto = self._new_widget_state.get_incoming_serialized(widget_id)
            if (
                stored_proto is not None
                and stored_proto.WhichOneof("value") == "string_value"
            ):
                incoming_serialized_value = stored_proto.string_value
        elif metadata.value_type == "string_array_value":
            stored_proto = self._new_widget_state.get_incoming_serialized(widget_id)
            if (
                stored_proto is not None
                and stored_proto.WhichOneof("value") == "string_array_value"
            ):
                incoming_serialized_values = list(stored_proto.string_array_value.data)

        # Whether the browser must be told the server's value because a client
        # value was refused, by either check:
        # - The boundary check, before callbacks, for a widget this session
        #   already registered (`_pending_resync`).
        # - The check below, for a widget this session never registered, such
        #   as after a reconnect. It runs before URL binding, so the URL can
        #   still seed the widget on initial load after a refusal.
        client_value_refused = False
        if widget_id in self._unregistered_client_ids:
            self._unregistered_client_ids.discard(widget_id)
            if self._check_unregistered_client_value(metadata, user_key):
                # A trigger resets anyway, so only a value is re-synced.
                client_value_refused = metadata.value_type not in _TRIGGER_PROTO_FIELDS
                # The captured wire labels belong to the refused value, so
                # option reconciliation must not fall back to them.
                incoming_serialized_value = None
                incoming_serialized_values = None
        if widget_id in self._pending_resync:
            self._pending_resync.discard(widget_id)
            client_value_refused = True

        previous_metadata = self._get_widget_metadata(widget_id)
        self._set_widget_metadata(metadata)
        # Registering is rendering: the run sends the widget to the browser,
        # even if it later replaces it or is interrupted.
        self._new_widget_state.rendered_ids.add(widget_id)
        if user_key is not None:
            # If the widget has a user_key, update its user_key:widget_id mapping
            self._set_key_widget_mapping(widget_id, user_key)

        # Handle query param binding
        url_binding_resolved = False
        # A disabled widget ignores its parameter, so the server corrects the
        # parameter to what the widget holds whenever it is present or history
        # navigation may have dropped it.
        correct_disabled_param = False
        if metadata.bind == "query-params" and user_key is not None:
            self._query_param_bound_widget_ids.add(widget_id)
            url_binding_resolved = self._handle_query_param_binding(
                metadata, user_key, widget_id
            )
            correct_disabled_param = metadata.disabled and (
                self.query_params.has_param(user_key)
                or (ctx is not None and ctx.is_history_navigation)
            )
            # Whenever the URL (or its absence) decided this widget's value, the
            # wire labels captured above belong to a discarded frontend value.
            # Clear them so callers do not reconcile options against it.
            if url_binding_resolved:
                incoming_serialized_value = None
                incoming_serialized_values = None
        elif metadata.bind is None and user_key is not None:
            # Widget stopped using bind — clean up any stale binding
            self._query_param_bound_widget_ids.discard(widget_id)
            self.query_params.unbind_and_clear_param(widget_id)

        # Keep persist_state tracking in sync (server-side only, no URL) and drop
        # the stored value if the tracker says it's no longer valid for this page.
        dropped_page_scoped_value = False
        if metadata.persist_state is not None and user_key is not None:
            current_page_hash = ctx.page_script_hash if ctx is not None else ""
            self._persist_tracker.register(
                widget_id, user_key, metadata.persist_state, current_page_hash
            )
            should_drop = self._persist_tracker.take_pending_drop(
                widget_id,
                user_key,
                current_page_hash,
                is_bound=metadata.bind == "query-params",
            )
            if should_drop:
                dropped_page_scoped_value = self._drop_widget_value(widget_id, user_key)
        elif metadata.persist_state is None and user_key is not None:
            # Widget stopped persisting — drop any stale tracking.
            self._persist_tracker.untrack(widget_id, user_key)

        if (
            widget_id not in self
            and (user_key is None or user_key not in self)
            and not url_binding_resolved
        ):
            # This is the first time the widget is registered, so we save its
            # value in widget state (unless we already seeded from URL).
            deserializer = metadata.deserializer
            initial_widget_value = deepcopy(deserializer(None))
            self._new_widget_state.set_from_value(widget_id, initial_widget_value)

        # Get the current value of the widget for use as its return value.
        # We return a copy, so that reference types can't be accidentally
        # mutated by user code.
        widget_value = cast("T", self[widget_id])
        widget_value = deepcopy(widget_value)

        # Sync bound widget value ↔ URL after value resolution.
        #
        # Non-default restore: write param when it was lost (page nav / remount).
        # The user_key-in-_old_state guard ensures this only fires for values
        # that were explicitly preserved under a user key by _remove_stale_widgets.
        # Compacted programmatic sets (st.session_state["k"] = v) are stored
        # under widget IDs only, so the guard correctly excludes them.
        #
        # Programmatic set (user_key in _new_session_state): sync URL when the
        # resolved value differs from the backend query snapshot, so reloads
        # stay consistent (see issue #14670).
        #
        # Default collapsing: remove stale params the frontend already cleared.
        # The backend's _query_params is not refreshed on same-page reruns, so
        # it can hold entries the frontend already deleted.  Cleaning them here
        # prevents _send_query_param_msg from re-broadcasting stale params.
        # Programmatic reset to default uses remove_param so the browser URL
        # is updated when the frontend still shows the old query string.
        restored_bound_value = False
        if metadata.bind == "query-params" and user_key is not None:
            default_value = metadata.deserializer(None)
            if correct_disabled_param:
                self._correct_disabled_param(metadata, user_key, widget_value)
            elif widget_value != default_value:
                if (
                    user_key in self._old_state
                    and not self.query_params.has_param(user_key)
                    and user_key not in self._new_session_state
                ):
                    serialized = metadata.serializer(widget_value)
                    self.query_params.set_corrected_value(
                        user_key,
                        serialized,
                        metadata.value_type,
                        url_formatter=metadata.url_formatter,
                    )
                    restored_bound_value = True
                elif (
                    user_key in self._new_session_state
                    and not url_binding_resolved
                    and (widget_id in self._old_state or user_key in self._old_state)
                ):
                    serialized = metadata.serializer(widget_value)
                    if not self.query_params.stored_param_matches_corrected_value(
                        user_key,
                        serialized,
                        metadata.value_type,
                        url_formatter=metadata.url_formatter,
                    ):
                        self.query_params.set_corrected_value(
                            user_key,
                            serialized,
                            metadata.value_type,
                            url_formatter=metadata.url_formatter,
                        )
            elif (
                user_key in self._new_session_state
                and not url_binding_resolved
                and self.query_params.has_param(user_key)
                and (widget_id in self._old_state or user_key in self._old_state)
            ):
                self.query_params.remove_param(user_key)
            else:
                self.query_params.discard_param_no_forward_msg(user_key)

        # A keyed widget with a non-default value from a previous run must tell
        # the frontend to adopt that value on (re)mount. Otherwise the UI mounts
        # at the element default and the next rerun overwrites session state.
        # This fires when:
        # - persist_state preserved a value under the user key or widget id
        # - a previous-run user-key write happened before the widget first
        #   registered (setdefault / session_state assignment while off-screen)
        #
        # What remount shows after hide/show:
        # - persist_state="session", or "page" on the same page: cleanup copies
        #   the current widget value onto the user key, so remount restores the
        #   last edit (not an earlier setdefault).
        # - persist_state=None with no independent user-key entry: cleanup drops
        #   the widget id and remount resets to the element default.
        # - persist_state=None after a user-key write before first registration:
        #   that user-key entry is ordinary session state and is not refreshed
        #   (later compaction stores the live value under the widget id). After
        #   unmount the widget id is dropped, so remount adopts the original
        #   user-key value rather than the last edit.
        # Overlap with restored_bound_value is harmless; both only feed the
        # OR below.
        restored_session_state_value = False
        if (
            user_key is not None
            and not self.is_new_state_value(user_key)
            and widget_id not in self._new_widget_state
            and (
                user_key in self._old_state
                or (metadata.persist_state is not None and widget_id in self._old_state)
            )
        ):
            default_value = metadata.deserializer(None)
            if widget_value != default_value:
                restored_session_state_value = True

        # widget_value_changed indicates to the caller that the widget's current
        # value is different from what is in the frontend. True when:
        # - the value changed this run;
        # - a bound value was restored to the URL — the frontend renders the
        #   widget for the first time on this page and must use the backend's
        #   resolved value instead of the widget's default;
        # - a previous-run user-key or persist_state value was restored from
        #   session state on (re)mount, for the same reason;
        # - a "page"-scoped value was dropped on a page switch, so the frontend
        #   must fall back to the default for the reused widget id;
        # - a client value was refused, so the browser still shows it. A
        #   programmatic value covers this already, through the first case.
        widget_value_changed = (
            (user_key is not None and self.is_new_state_value(user_key))
            or restored_bound_value
            or restored_session_state_value
            or dropped_page_scoped_value
            or client_value_refused
        )

        return RegisterWidgetResult(
            widget_value,
            widget_value_changed,
            incoming_serialized_value=incoming_serialized_value,
            incoming_serialized_values=incoming_serialized_values,
            previous_metadata=previous_metadata,
        )

    def _check_unregistered_client_value(
        self, metadata: WidgetMetadata[Any], user_key: str | None
    ) -> bool:
        """Check a client value for a widget registering for the first time.

        The value gets the same checks as a value for a registered widget,
        against this run's metadata. It counts as unchanged if it equals the
        value the widget would hold had the client sent nothing: a value under
        its user key, such as one set through ``st.session_state``, or else its
        default. An accepted value is cached deserialized, and a refused one is
        dropped as if never sent.

        A trigger is checked the same way, so a click that is the first
        interaction after a reconnect to a new session counts: the widget
        returns it in this run. Its callback does not run, because callbacks run
        before the script body, while the widget has no metadata yet.

        Returns
        -------
        bool
            Whether the value was refused.
        """
        widget_id = metadata.id
        wstate = self._new_widget_state.states.get(widget_id)
        if not isinstance(wstate, Serialized):
            return False
        state = wstate.value
        previous = metadata.deserializer(None)
        if user_key is not None:
            try:
                # Looked up by key only: the widget ID holds the client value.
                previous = self._getitem(None, user_key)
            except KeyError:
                pass
        # The widget is registering in this run, which renders it.
        result = widget_checks.check_client_value(
            state,
            metadata=metadata,
            previous=previous,
            is_rendered=True,
        )
        violation = result.violation
        if widget_checks.browser_refuses(violation):
            self._new_widget_state.drop(widget_id)
            widget_checks.log_violation(
                widget_id, violation, warned=self._warned_widget_ids
            )
            return True
        self._new_widget_state.cache_value(widget_id, result.value, state)
        return False

    def _correct_disabled_param(
        self, metadata: WidgetMetadata[Any], user_key: str, value: Any
    ) -> None:
        """Rewrite or remove a disabled bound widget's parameter to match ``value``.

        The address bar must not claim a value the widget ignored, so the
        server rewrites or removes the parameter and tells the browser. A
        parameter that already parses to the widget's serialized value, such as
        an ISO date or a cleared widget's ``?key=``, is left as written.
        """
        if value == metadata.deserializer(None):
            self.query_params.remove_param(user_key)
            return
        try:
            serialized = metadata.serializer(value)
        except Exception:
            # A `format_func` can raise for a held option that this run's
            # options dropped. The widget then resets to a current option, and
            # `reset_state_value` corrects the parameter.
            return
        if not self._url_param_matches(metadata, user_key, serialized):
            self.query_params.set_corrected_value(
                user_key,
                serialized,
                metadata.value_type,
                url_formatter=metadata.url_formatter,
            )

    def _url_param_matches(
        self, metadata: WidgetMetadata[Any], user_key: str, serialized: Any
    ) -> bool:
        """Whether the widget's URL parameter parses to ``serialized``.

        The parameter is parsed as seeding parses it, so equivalent text, such
        as an ISO date for a date slider or ``?key=`` for a cleared widget,
        matches. It is compared before deserializing, because a deserializer
        can map an unknown option or an overlong text onto the held value.
        """
        if not self.query_params.has_param(user_key):
            return False
        url_value = self.query_params.get_all(user_key)
        if is_empty_url_value(url_value) and not metadata.clearable:
            return False
        try:
            return bool(parse_url_param(url_value, metadata.value_type) == serialized)
        except (ValueError, TypeError, IndexError):
            return False

    def _url_has_priority(
        self, widget_id: str, user_key: str, *, is_history_navigation: bool
    ) -> bool:
        """Whether binding's priority rules let the URL decide a widget's value.

        On history navigation the URL always does. Otherwise a client value for
        the widget wins, and after the widget's first run so does a value that
        code set in ``st.session_state``.
        """
        if is_history_navigation:
            return True
        if widget_id in self._new_widget_state:
            return False
        return (
            widget_id not in self._old_state or user_key not in self._new_session_state
        )

    def _handle_query_param_binding(
        self, metadata: WidgetMetadata[T], user_key: str, widget_id: str
    ) -> bool:
        """Handle query param binding for a widget.

        Registers the binding, then attempts to seed the widget's value from URL
        based on priority rules:

        Normal reruns:
        - Initial load: URL wins (enables shareable URLs)
        - Subsequent reruns: session_state values win
        - User interaction (frontend value) always wins

        History navigation (``is_history_navigation``):
        - URL wins, including when the param is missing or invalid
        - Code-assigned ``st.session_state`` values for this run are overridden
        - A missing param restores the widget default, overriding a value
          assigned in ``st.session_state`` before the widget call. Initial load
          leaves that assignment in place; on history navigation the restored
          entry had no param, so the default is what the URL asks for.

        A disabled widget accepts no client input, and the URL is client input,
        so it is never seeded: it keeps its default or previous value, and
        ``register_widget`` corrects the parameter.

        Returns True if the widget's value was resolved here (seeded from the URL,
        or reset to the default on history navigation), False otherwise.
        """
        # Register the widget binding
        ctx = get_script_run_ctx()
        script_hash = ThreadState.get().active_script_hash if ctx is not None else ""
        is_history_navigation = ctx is not None and ctx.is_history_navigation
        self.query_params.bind_widget(
            param_key=user_key,
            widget_id=widget_id,
            value_type=metadata.value_type,
            script_hash=script_hash,
        )
        if metadata.disabled:
            return False

        # Check priority rules - skip seeding if user/code has already set a value.
        if not self._url_has_priority(
            widget_id, user_key, is_history_navigation=is_history_navigation
        ):
            return False
        if widget_id in self._new_widget_state:
            # History navigation must discard preserved widget state so the URL
            # can seed. Omit only strips the incoming proto; this also drops
            # values copied into _new_widget_state on MPA page change and
            # first-time binds.
            del self._new_widget_state[widget_id]

        url_value = self.query_params.get_initial_value(user_key)
        if url_value is not None and self._seed_widget_from_url(
            metadata, user_key, widget_id, url_value
        ):
            return True
        if not is_history_navigation:
            return False
        # The restored history entry carried no usable value for this param, so
        # the default is what the URL asks for — even over a same-run
        # st.session_state assignment. Initial load leaves that assignment in
        # place when the param is absent.
        default_value = metadata.deserializer(None)
        self._new_widget_state.set_from_value(widget_id, default_value)
        self._new_session_state[user_key] = default_value
        return True

    def _seed_widget_from_url(
        self,
        metadata: WidgetMetadata[T],
        user_key: str,
        widget_id: str,
        url_value: str | list[str],
    ) -> bool:
        """Parse URL value, seed widget state, and auto-correct URL if needed.

        This method:
        1. Checks if the URL value is empty and handles based on clearable
        2. Parses the raw URL string using the widget's value_type
        3. Deserializes to the widget's native value format
        4. Handles invalid values (clears URL param, returns False), checking
           the value with the widget's validator and repairing what it can
        5. Stores valid values in both widget state and session state
        6. Auto-corrects the URL if the value was clamped/filtered

        Returns True if seeding succeeded, False if the URL value was invalid.
        """
        # Check if URL value is empty (e.g., ?foo= with no value)
        if is_empty_url_value(url_value) and not metadata.clearable:
            # Widget doesn't allow empty state - clear the invalid param
            self._clear_url_param(user_key)
            return False

        try:
            parsed_value = parse_url_param(url_value, metadata.value_type)
            deserialized_value = metadata.deserializer(parsed_value)
            default_value = metadata.deserializer(None)

            # If the deserialized value equals the default, clear the param.
            # Default values should not be kept in the URL — this matches the
            # frontend's shouldClearUrlParam behavior. This handles:
            # 1. Valid input that equals the default (e.g., ?dark_mode=FALSE)
            # 2. Invalid input that the deserializer rejected and fell back to default
            # 3. Valid input that normalized to match the default (e.g., "000000" -> "#000000")
            if deserialized_value == default_value:
                self._clear_url_param(user_key)
                return False

            # Handle case where all URL values were invalid (filtered to empty list).
            # For array types, parsed_value is always a list. If it had values that
            # were all filtered by the deserializer (e.g., invalid options), clear URL.
            if (
                isinstance(deserialized_value, list)
                and len(deserialized_value) == 0
                and parsed_value  # Non-empty list means URL had values
            ):
                self._clear_url_param(user_key)
                return False

            # For string_value selection widgets (radio, selectbox), validate
            # that the parsed URL value is a known option. The deserializer
            # passes unknown options through as-is (needed for dynamic option
            # changes and accept_new_options), so we check here instead.
            # Widgets opt in by passing formatted_options to register_widget.
            if (
                metadata.formatted_options is not None
                and metadata.value_type == "string_value"
                and isinstance(parsed_value, str)
                and parsed_value not in metadata.formatted_options
            ):
                self._clear_url_param(user_key)
                return False

            # For string_array_value widgets (e.g. multiselect, select_slider),
            # sanitize the parsed URL values: filter invalid options, optionally
            # deduplicate, and enforce max length.
            if metadata.value_type == "string_array_value" and isinstance(
                parsed_value, list
            ):
                sanitized = _sanitize_url_array(
                    parsed_value,
                    valid_options=metadata.formatted_options,
                    max_length=metadata.max_array_length,
                    allow_duplicates=metadata.allow_url_duplicates,
                )
                if sanitized is not None:
                    if not sanitized:
                        self._clear_url_param(user_key)
                        return False
                    deserialized_value = metadata.deserializer(sanitized)
                    if deserialized_value == default_value:
                        self._clear_url_param(user_key)
                        return False

            # Check the value against the widget's own rules, after the array
            # repairs above. Clear the param when the value can't be repaired
            # or equals the default.
            deserialized_value, is_valid = _validate_url_value(
                metadata, deserialized_value
            )
            if not is_valid or deserialized_value == default_value:
                self._clear_url_param(user_key)
                return False

            # Store the value in widget and session state
            self._new_widget_state.set_from_value(widget_id, deserialized_value)
            self._new_session_state[user_key] = deserialized_value

            # Auto-correct URL if value was clamped/filtered
            self._auto_correct_url_if_needed(
                metadata, user_key, parsed_value, deserialized_value
            )
            return True

        except Exception as e:
            # Expected parse/lookup errors come from hand-edited URLs; log
            # anything else at warning level so internal regressions stay
            # visible. Omit the message because it may quote the value.
            expected = isinstance(e, (ValueError, TypeError, IndexError, KeyError))
            log = _LOGGER.debug if expected else _LOGGER.warning
            log(
                "Invalid URL value for bound widget '%s', clearing param (%s).",
                user_key,
                type(e).__name__,
            )
            self._clear_url_param(user_key)
            return False

    def _clear_url_param(self, user_key: str) -> None:
        """Clear an invalid URL parameter and notify frontend."""
        self.query_params.remove_param(user_key)

    def _auto_correct_url_if_needed(
        self,
        metadata: WidgetMetadata[T],
        user_key: str,
        parsed_value: Any,
        deserialized_value: Any,
    ) -> None:
        """Auto-correct URL if the value was clamped or filtered."""
        serialized_value = metadata.serializer(deserialized_value)
        if serialized_value == parsed_value:
            return  # No correction needed

        self.query_params.set_corrected_value(
            user_key,
            serialized_value,
            metadata.value_type,
            url_formatter=metadata.url_formatter,
        )

    def __contains__(self, key: str) -> bool:
        try:
            self[key]
        except KeyError:
            return False
        else:
            return True

    def get_stats(
        self,
        family_names: Sequence[str] | None = None,  # noqa: ARG002
    ) -> dict[str, list[CacheStat]]:
        if config.get_option("server.enableExpensiveMemoryStats"):
            from streamlit.runtime.stats import safe_sizeof

            byte_length = safe_sizeof(self)
        else:
            # Use a cheap item-count proxy instead of traversing the session
            # state values, which can be very expensive.
            byte_length = len(self)

        stat = CacheStat("st_session_state", "", byte_length)
        # In general, get_stats methods need to be able to return only requested stat
        # families, but this method only returns a single family, and we're guaranteed
        # that it was one of those requested if we make it here.
        return {CACHE_MEMORY_FAMILY: [stat]}

    def _check_serializable(self) -> None:
        """Verify that everything added to session state can be serialized.
        We use pickleability as the metric for serializability, and test for
        pickleability by just trying it.
        """
        for k in self:
            try:
                pickle.dumps(self[k])
            except Exception as e:
                err_msg = (
                    f"Cannot serialize the value (of type `{type(self[k])}`) of '{k}' in "
                    "st.session_state. Streamlit has been configured to use "
                    "[pickle](https://docs.python.org/3/library/pickle.html) to "
                    "serialize session_state values. Please convert the value to a "
                    "pickle-serializable type. To learn more about this behavior, "
                    "see [our docs](https://docs.streamlit.io/knowledge-base/using-streamlit/serializable-session-state)."
                )
                raise UnserializableSessionStateError(err_msg) from e

    def maybe_check_serializable(self) -> None:
        """Verify that session state can be serialized, if the relevant config
        option is set.

        See `_check_serializable` for details.
        """
        if config.get_option("runner.enforceSerializableSessionState"):
            self._check_serializable()


def _is_internal_key(key: str) -> bool:
    return key.startswith(STREAMLIT_INTERNAL_KEY_PREFIX)


def _is_stale_widget(
    metadata: WidgetMetadata[Any] | None,
    active_widget_ids: frozenset[str],
    fragment_ids_this_run: list[str] | None,
) -> bool:
    if not metadata:
        return True

    # If we're running 1 or more fragments, but this widget is unrelated to any of the
    # fragments that we're running, then it should not be marked as stale as its value
    # may still be needed for a future fragment run or full script run.
    return not (
        metadata.id in active_widget_ids
        or (fragment_ids_this_run and metadata.fragment_id not in fragment_ids_this_run)
    )


def _is_in_removed_fragment(
    metadata: WidgetMetadata[Any],
    widget_ids_this_run: frozenset[str],
    fragment_storage: FragmentStorage,
) -> bool:
    """Whether a widget the run did not register belongs to a fragment that is gone.

    A fragment run removes the nested fragments its fragments ran without
    calling again (``FragmentStorage.clear_stale_descendants``), and the browser
    removes their elements with them. ``fragment_ids_this_run`` names only the
    fragments the client asked for, so ``_is_stale_widget`` keeps those widgets.
    A rerun request from a removed fragment is already dropped
    (``AppSession.request_rerun``).
    """
    fragment_id = metadata.fragment_id
    return (
        fragment_id is not None
        and metadata.id not in widget_ids_this_run
        and not fragment_storage.contains(fragment_id)
    )


@dataclass
class SessionStateStatProvider(StatsProvider):
    _session_mgr: SessionManager

    @property
    def stats_families(self) -> Sequence[str]:
        return (CACHE_MEMORY_FAMILY,)

    def get_stats(
        self,
        family_names: Sequence[str] | None = None,  # noqa: ARG002
    ) -> dict[str, list[CacheStat]]:
        stats: list[CacheStat] = []
        for session_info in self._session_mgr.list_active_sessions():
            session_state = session_info.session.session_state
            session_stats = session_state.get_stats()
            for family_stats in session_stats.values():
                stats.extend(family_stats)
        if not stats:
            return {}
        # In general, get_stats methods need to be able to return only requested stat
        # families, but this method only returns a single family, and we're guaranteed
        # that it was one of those requested if we make it here.
        return {CACHE_MEMORY_FAMILY: group_cache_stats(stats)}
