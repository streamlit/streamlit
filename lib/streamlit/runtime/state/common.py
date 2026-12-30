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

"""Functions and data structures shared by session_state.py and widgets.py."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Generic,
    Literal,
    Protocol,
    TypeAlias,
    TypeGuard,
    TypeVar,
    cast,
    get_args,
)

from streamlit import util
from streamlit.errors import StreamlitAPIException, StreamlitValueError
from streamlit.proto.WidgetStates_pb2 import WidgetState as WidgetStateProto

if TYPE_CHECKING:
    from streamlit.runtime.state.session_state import SessionState
    from streamlit.runtime.state.widget_checks import Violation

GENERATED_ELEMENT_ID_PREFIX: Final = "$$ID"
TESTING_KEY = "$$STREAMLIT_INTERNAL_KEY_TESTING"


T = TypeVar("T")
T_co = TypeVar("T_co", covariant=True)


WidgetArgs: TypeAlias = tuple[Any, ...] | list[Any]
WidgetKwargs: TypeAlias = dict[str, Any]
WidgetCallback: TypeAlias = Callable[..., None]

# Type for the on_change mode parameter.
# "rerun" (default): triggers a rerun when the widget value changes
# "ignore": stores the value without triggering a rerun
OnChangeMode: TypeAlias = Literal["rerun", "ignore"]

# Type for the bind parameter on widgets
# Currently only supports binding to query params
BindOption: TypeAlias = Literal["query-params"] | None

# Type for the persist_state parameter on widgets.
# "page" keeps the widget value while it is not rendered on the same page.
# "session" keeps it for the whole session, including across page switches.
PersistStateOption: TypeAlias = Literal["page", "session"] | None

# A deserializer receives the value from whatever field is set on the
# WidgetState proto, and returns a regular python value. A serializer
# receives a regular python value, and returns something suitable for
# a value field on WidgetState proto. They should be inverses.
WidgetDeserializer: TypeAlias = Callable[[Any], T]
WidgetSerializer: TypeAlias = Callable[[T], Any]

# The array value field names are part of the larger set of possible value
# field names. See the explanation for said set below. The message types
# associated with these fields are distinguished by storing data in a `data`
# field in their messages, meaning they need special treatment in certain
# circumstances. Hence, they need their own, dedicated, sub-type.
ArrayValueFieldName: TypeAlias = Literal[
    "double_array_value",
    "int_array_value",
    "string_array_value",
]

# A frozenset containing the allowed values of the ArrayValueFieldName type.
# Useful for membership checking.
_ARRAY_VALUE_FIELD_NAMES: Final = frozenset(
    cast(
        "tuple[ArrayValueFieldName, ...]",
        # NOTE: get_args is not recursive, so this only works as long as
        # ArrayValueFieldName remains flat.
        get_args(ArrayValueFieldName),
    )
)

# These are the possible field names that can be set in the `value` oneof-field
# of the WidgetState message (schema found in .proto/WidgetStates.proto).
# We need these as a literal type to ensure correspondence with the protobuf
# schema in certain parts of the python code.
# TODO(harahu): It would be preferable if this type was automatically derived
#  from the protobuf schema, rather than manually maintained. Not sure how to
#  achieve that, though.
ValueFieldName: TypeAlias = Literal[
    ArrayValueFieldName,
    "arrow_value",
    "bool_value",
    "bytes_value",
    "double_value",
    "file_uploader_state_value",
    "int_value",
    "json_value",
    "json_trigger_value",
    "string_value",
    "trigger_value",
    "string_trigger_value",
    "chat_input_value",
]


# Value fields whose type is a message, which is copied rather than assigned.
_MESSAGE_VALUE_FIELD_NAMES: Final = frozenset(
    {
        "arrow_value",
        "chat_input_value",
        "file_uploader_state_value",
        "string_trigger_value",
    }
)


def is_array_value_field_name(obj: object) -> TypeGuard[ArrayValueFieldName]:
    return obj in _ARRAY_VALUE_FIELD_NAMES


def unpack_widget_state_value(widget_state: WidgetStateProto) -> Any:
    """Return what a widget's deserializer receives for ``widget_state``.

    That is the set ``value`` field, with a message that keeps its payload in
    ``data`` unwrapped and JSON text parsed. A cleared value is ``None``.
    """
    field_name = widget_state.WhichOneof("value")
    if field_name is None:
        return None
    value = getattr(widget_state, field_name)
    if is_array_value_field_name(field_name) or field_name == "string_trigger_value":
        return value.data
    if field_name == "json_value":
        return json.loads(value)
    return value


def pack_widget_state_value(
    widget_id: str, field_name: ValueFieldName | None, serialized: Any
) -> WidgetStateProto:
    """Return the ``WidgetState`` that carries a serialized widget value.

    Write a widget serializer's output, ``serialized``, to ``field_name``. If
    ``field_name`` is None, or ``serialized`` is None for a scalar field, leave
    the value unset.
    """
    state = WidgetStateProto(id=widget_id)
    if field_name is None:
        return state
    if is_array_value_field_name(field_name):
        getattr(state, field_name).data.extend(serialized)
    elif field_name in {"json_value", "json_trigger_value"}:
        setattr(state, field_name, json.dumps(serialized))
    elif field_name in _MESSAGE_VALUE_FIELD_NAMES:
        getattr(state, field_name).CopyFrom(serialized)
    elif serialized is not None:
        # A proto field is not nullable, so a None value is left unset.
        setattr(state, field_name, serialized)
    return state


class WidgetValidator(Protocol):
    """Checks one changed client value, usually a serde's ``validate`` method."""

    def __call__(
        self,
        ui_value: Any,
        *,
        previous: Any = None,
        value: Any = None,
    ) -> Violation | None:
        """Return a violation for one changed client value, or None.

        ``ui_value`` is the unpacked wire value, ``value`` is that value after
        the widget's deserializer, and ``previous`` is the stored value.
        """


# Repairs the wire form of a bound widget's URL value that its validator
# refused, usually a serde's `repair` method. It returns the repaired wire value,
# which URL seeding validates again, or None when the value cannot be repaired.
WidgetUrlRepairer: TypeAlias = Callable[[Any, "Violation"], Any]


# Formats a bound widget's serialized value as the value(s) of its URL
# parameter, usually a serde's `format_for_url` method.
WidgetUrlFormatter: TypeAlias = Callable[[Any], str | list[str]]


# Optional hook that allows a widget to customize how its value should be
# presented in `st.session_state` without altering the underlying stored value
# or callback semantics. The presenter receives the widget's base value and the
# SessionState instance in case it needs to access additional widget state.
WidgetValuePresenter: TypeAlias = Callable[[Any, "SessionState"], Any]


@dataclass(frozen=True)
class WidgetMetadata(Generic[T]):
    """Metadata associated with a single widget. Immutable."""

    id: str
    deserializer: WidgetDeserializer[T] = field(repr=False)
    serializer: WidgetSerializer[T] = field(repr=False)
    value_type: ValueFieldName

    # An optional user-code callback invoked when the widget's value changes.
    # Widget callbacks are called at the start of a script run, before the
    # body of the script is executed.
    callback: WidgetCallback | None = None

    # An optional dictionary of event names to user-code callbacks. These are
    # invoked when the corresponding widget event occurs. Callbacks are called
    # at the start of a script run, before the body of the script is executed.
    # Right now, multiple callbacks are only supported for widgets with a
    # `value_type` of `json_value` or `json_trigger_value`. The keys in this
    # dictionary should correspond to keys in the widget's JSON state.
    callbacks: dict[str, WidgetCallback] | None = None
    callback_args: WidgetArgs | None = None
    callback_kwargs: WidgetKwargs | None = None

    fragment_id: str | None = None

    # Optional presenter hook used for customizing the user-visible value in
    # st.session_state. This is intended for advanced widgets (e.g. Custom
    # Components v2) that need to synthesize a presentation-only value from
    # multiple internal widget states.
    presenter: WidgetValuePresenter | None = None

    # Optional binding for the widget's value to external state (e.g. query params)
    bind: BindOption = None

    # Optional server-side persistence of the widget's value when it is not
    # rendered. "page" keeps the value while on the same page; "session" keeps it
    # for the whole session, including across page switches. None disables it.
    persist_state: PersistStateOption = None

    # The list of valid formatted option strings for selection widgets.
    # When set, _seed_widget_from_url validates URL values against this list and
    # rejects any that aren't valid options (e.g., ?foo=invalid). Widgets with a fixed set
    # of options (radio, selectbox) pass this; widgets that accept arbitrary values (selectbox
    # with accept_new_options=True) should not, since any string is valid.
    formatted_options: list[str] | None = None

    # Whether the widget can be cleared to an empty state (reflects widget's UI behavior).
    # When True, an empty URL param (e.g., ?foo=) will seed the widget with an empty value.
    # When False, an empty URL param will be ignored and the widget uses its default.
    # Examples:
    #   - multiselect: always clearable (users can remove all selections)
    #   - checkbox: never clearable (always has a boolean value)
    #   - selectbox: clearable only if index=None (allows "no selection" state)
    clearable: bool = False

    # Maximum number of elements allowed in array-valued widgets (e.g. multiselect
    # max_selections). When set, _seed_widget_from_url truncates URL-seeded arrays
    # that exceed this limit to the first max_array_length values, preventing URL
    # params from triggering selection-count errors.
    max_array_length: int | None = None

    # Whether duplicate values in URL array params are semantically valid for this
    # widget. When False (default), _sanitize_url_array deduplicates URL values
    # (e.g., ?tags=Red&tags=Red → ["Red"]) because the UI prevents duplicate
    # selections (multiselect). When True, duplicates are preserved because the UI
    # allows them (e.g., select_slider range mode: ?color=red&color=red is a valid
    # zero-width range).
    allow_url_duplicates: bool = False

    # Whether the widget is disabled. A disabled widget cannot be interacted with
    # in the browser, so it accepts no client value. The boundary check enforces
    # this against the widget's latest registration (see `widget_checks`), even
    # if the client still shows an older run: any changed client value is
    # dropped and its callback does not run, guarding against forged
    # WidgetState values.
    # A bound widget also ignores its URL parameter while disabled.
    disabled: bool = False

    # Checks a changed client value against the widget's own rules, usually the
    # serde's `validate` method. The boundary check calls it with the unpacked
    # wire value before callbacks run (see `widget_checks`). None adds no rule
    # beyond the accepted fields and the deserializer.
    validator: WidgetValidator | None = field(default=None, repr=False)

    # How a bound widget repairs a URL value its validator refuses, such as a
    # select slider's unknown label replaced by its default's. None repairs
    # nothing, so URL seeding clears such a parameter.
    url_repairer: WidgetUrlRepairer | None = field(default=None, repr=False)

    # How the server writes a bound widget's value to its URL parameter, so the
    # URL matches what the frontend writes, such as a date slider's ISO dates
    # instead of its microsecond timestamps. None writes the serialized value
    # as text.
    url_formatter: WidgetUrlFormatter | None = field(default=None, repr=False)

    # The wire fields a client may send. None means only `value_type`. Only a
    # widget whose frontend sends more than one field sets it, such as a
    # Components v1 component, which may send JSON, bytes, or an Arrow table.
    accepted_value_fields: frozenset[ValueFieldName] | None = None

    def __repr__(self) -> str:
        return util.repr_(self)


@dataclass(frozen=True)
class RegisterWidgetResult(Generic[T_co]):
    """Result returned by the `register_widget` family of functions/methods.

    Should be usable by widget code to determine what value to return, and
    whether to update the UI.

    Parameters
    ----------
    value : T_co
        The widget's current value, or, in cases where the true widget value
        could not be determined, an appropriate fallback value.

        This value should be returned by the widget call.
    value_changed : bool
        True if the widget's value is different from the value most recently
        returned from the frontend.

        Implies an update to the frontend is needed.
    incoming_serialized_value : str or None
        The widget's stored serialized (wire) value as it entered this run,
        captured before this run's serializer was applied. ``None`` for
        non-string widgets or when no value is stored yet. Because it's the raw
        wire form (not re-derived from the deserialized ``value``), callers can
        reconcile a stored value against freshly computed state even when the
        deserialized value is stale.
    incoming_serialized_values : list of str or None
        The array-widget counterpart of ``incoming_serialized_value``: the
        stored serialized (wire) values as they entered this run, captured
        before this run's serializer was applied. ``None`` for non-array
        widgets or when no value is stored yet. Because these are the raw wire
        labels (not re-derived from the deserialized ``value``), callers can
        detect that a stored selection's formatted label changed between runs
        even when the deserialized value is unchanged.
    previous_metadata : WidgetMetadata or None
        The widget's metadata from its previous registration, or ``None`` if
        this session registers it for the first time.
    """

    value: T_co
    value_changed: bool
    incoming_serialized_value: str | None = None
    incoming_serialized_values: list[str] | None = None
    previous_metadata: WidgetMetadata[Any] | None = None

    @classmethod
    def failure(
        cls: type[RegisterWidgetResult[T]],
        deserializer: WidgetDeserializer[T],
    ) -> RegisterWidgetResult[T]:
        """The canonical way to construct a RegisterWidgetResult in cases
        where the true widget value could not be determined.
        """
        return cls(value=deserializer(None), value_changed=False)


def user_key_from_element_id(element_id: str) -> str | None:
    """Return the user key portion of a element id, or None if the id does not
    have a user key.

    TODO This will incorrectly indicate no user key if the user actually provides
    "None" as a key, but we can't avoid this kind of problem while storing the
    string representation of the no-user-key sentinel as part of the element id.
    """
    user_key: str | None = element_id.split("-", maxsplit=2)[-1]
    return None if user_key == "None" else user_key


def is_element_id(key: str) -> bool:
    """True if the given session_state key has the structure of a element ID."""
    return key.startswith(GENERATED_ELEMENT_ID_PREFIX)


def is_keyed_element_id(key: str) -> bool:
    """True if the given session_state key has the structure of a element ID
    with a user_key.
    """
    return is_element_id(key) and not key.endswith("-None")


def require_valid_user_key(key: str) -> None:
    """Raise an Exception if the given user_key is invalid."""
    if key == "":
        # Empty string is invalid input, not a missing required parameter: key is
        # optional on most widgets.
        raise StreamlitValueError(
            "key",
            ["a non-empty string"],
        )
    if is_element_id(key):
        raise StreamlitAPIException(
            f"Keys beginning with {GENERATED_ELEMENT_ID_PREFIX} are reserved.",
            error_id="reserved-generated-element-id-prefix",
        )


def validate_on_change_mode(
    callback: object,
    *,
    supported_modes: Collection[OnChangeMode],
    none_supported: bool = True,
    param_name: str = "on_change",
) -> WidgetCallback | None:
    """Validate a callback parameter and return its normalized callback.

    Callables are always valid. ``None`` is valid only when ``none_supported``
    is true, and mode strings are valid only when included in
    ``supported_modes``. Valid non-callback values normalize to ``None`` because
    their behavior is handled separately by the widget.

    Raises
    ------
    StreamlitAPIException
        If `callback` is a valid mode string but the widget does not support
        callback modes.
    StreamlitValueError
        If `callback` is not `None`, not callable, and not a valid supported
        mode string.
    """
    if callback is None and none_supported:
        return None
    if callable(callback):
        return cast("WidgetCallback", callback)

    # Require a str before membership so array-like values (e.g. NumPy arrays)
    # cannot raise an ambiguous-truth ValueError from ``==``.
    all_modes = get_args(OnChangeMode)
    if isinstance(callback, str) and callback in all_modes:
        if callback in supported_modes:
            return None
        raise StreamlitAPIException(
            f'`{param_name}="{callback}"` is not supported on this widget. '
            f"Pass a callback, or omit `{param_name}`.",
            error_id="unsupported-on-change-mode",
        )

    valid_values = ["a callback function"]
    if supported_modes:
        valid_values = [repr(mode) for mode in supported_modes] + valid_values
    raise StreamlitValueError(param_name, valid_values)
