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

"""Check a widget value a client sent before the session acts on it.

A browser and the agent API both send ``WidgetState`` protos. Before any
callback runs, ``SessionState`` checks the last entry a message holds for
each widget, once, against the widget's latest registration, which can be
newer than the run the client shows. A value for a widget the session has no
metadata for is checked when that widget registers. ``check_client_value``
reports a violation and never acts on it: a browser session drops the value
(``SessionState``), and the agent API refuses the request.

The checks run in this order, and the first violation wins:

1. The wire field is one the widget accepts (``wrong_type``).
2. The widget's deserializer can read the value (``unreadable``).
3. An unchanged value passes.
4. The widget is not disabled (``disabled``).
5. The widget's own validator, ``WidgetMetadata.validator``.
"""

from __future__ import annotations

import traceback
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Literal,
    NamedTuple,
    TypeAlias,
    get_args,
)

from streamlit import config
from streamlit.logger import get_logger
from streamlit.runtime.state.common import ValueFieldName, unpack_widget_state_value

if TYPE_CHECKING:
    from collections.abc import Mapping

    from streamlit.proto.WidgetStates_pb2 import WidgetState as WidgetStateProto
    from streamlit.runtime.state.common import WidgetMetadata

_LOGGER: Final = get_logger(__name__)

ViolationKind: TypeAlias = Literal[
    # The value arrived in a wire field the widget does not read.
    "wrong_type",
    # Unpacking, deserializing, or validating the value failed or raised.
    "unreadable",
    # The widget was disabled at its latest registration.
    "disabled",
]


class Violation(NamedTuple):
    """Why a client value is refused."""

    kind: ViolationKind
    # Facts that explain the refusal, such as the accepted fields. Never the
    # sent value, which may be a password. The default is read-only because
    # every Violation shares it.
    detail: Mapping[str, Any] = MappingProxyType({})


class CheckResult(NamedTuple):
    """What ``check_client_value`` found for one ``WidgetState``."""

    violation: Violation | None
    # The deserialized value, once the deserializer has read it.
    value: Any = None
    # Whether the value was accepted and differs from the stored one, so its
    # callback runs. False for every refused value.
    changed: bool = False


# The wire field a widget accepts unless it lists others, built once for the
# hot path.
_DEFAULT_FIELDS: Final[Mapping[ValueFieldName, frozenset[ValueFieldName]]] = {
    value_type: frozenset({value_type}) for value_type in get_args(ValueFieldName)
}

# Kinds a correct browser can cause in a sync race, such as a rerun that
# disables a widget just before the user's change arrives. They are logged at
# debug level, because a forged value of these kinds looks the same as a race.
_RACE_KINDS: Final[frozenset[ViolationKind]] = frozenset({"disabled"})

_UNREADABLE: Final = Violation("unreadable")
_DISABLED: Final = Violation("disabled")

# The fixed text that starts every refusal log line. The e2e parity gate looks
# for it in the server output, through copies in e2e_playwright/conftest.py and
# pytest.ini, which widget_checks_test.py checks against this one.
REFUSAL_LOG_MARKER: Final = "Refused a client value for widget"

# Ends the explanation of a kind that a correct browser never causes.
_NEVER_SENT: Final = (
    "The Streamlit frontend never sends that, so the message was forged or came "
    "from a different frontend version."
)

_EXPLANATIONS: Final[Mapping[ViolationKind, str]] = {
    "wrong_type": (
        f"It arrived in a wire field this widget does not read. {_NEVER_SENT}"
    ),
    # A validator that raises is refused as unreadable too, after logging its
    # own error.
    "unreadable": (
        "The widget could not read or check it. Unless a validator error was "
        "logged just before this, the message was forged or came from a "
        "different frontend version."
    ),
    "disabled": (
        "The widget was disabled at its latest registration. A change from an "
        "older view can arrive after the widget becomes disabled."
    ),
}


def _accepted_value_fields(metadata: WidgetMetadata[Any]) -> frozenset[ValueFieldName]:
    """Return the wire fields a widget accepts from a client.

    These are the fields the frontend sends for the widget, which for most
    widgets is only the ``value_type`` it registered. A widget whose frontend
    sends more than one lists them in ``WidgetMetadata.accepted_value_fields``.
    """
    if metadata.accepted_value_fields is not None:
        return metadata.accepted_value_fields
    return _DEFAULT_FIELDS.get(metadata.value_type) or frozenset({metadata.value_type})


def check_client_value(
    state: WidgetStateProto,
    *,
    metadata: WidgetMetadata[Any],
    previous: Any,
    compare_wire: bool = False,
    stored_state: WidgetStateProto | None = None,
) -> CheckResult:
    """Check one ``WidgetState`` a client sent against a widget's metadata.

    Never raises. If a validator raises, logs the exception without the client
    value and refuses the value as ``unreadable``.

    Parameters
    ----------
    state : WidgetState
        The state the client sent.
    metadata : WidgetMetadata
        The widget's latest registration.
    previous : Any
        The widget's stored value, deserialized.
    compare_wire : bool
        How an unchanged value is recognized.

        - ``False``, for a browser session: "unchanged" means the deserialized
          value equals ``previous``.
        - ``True``, for the agent API: "unchanged" means the wire form equals
          ``stored_state``. This is stricter: a value the deserializer converts
          onto the stored one, such as ``2.5`` for an integer input holding
          ``2``, still reaches the validator.

        A ``state`` with no value field reads as the default without a
        conversion, so it is compared deserialized either way.
    stored_state : WidgetState or None
        The serialized stored value, used when ``compare_wire`` is true. Pass
        ``None`` when no serialized stored value is available, in which case
        any state carrying a value field counts as changed.

    Returns
    -------
    CheckResult
        The first violation, or ``None``, with the deserialized value once the
        deserializer has read it.
    """
    # The wire field. No field at all is the unset form, which every widget
    # accepts.
    field = state.WhichOneof("value")
    if field is not None:
        fields = _accepted_value_fields(metadata)
        if field not in fields:
            return CheckResult(
                Violation(
                    "wrong_type",
                    MappingProxyType({"received": field, "expected": sorted(fields)}),
                )
            )

    # The deserializer reads the value. Any exception counts, such as
    # a JSON parse error or an upload with a disallowed file name.
    try:
        ui_value = unpack_widget_state_value(state)
        value = metadata.deserializer(ui_value)
    except Exception:
        return CheckResult(_UNREADABLE)

    # An unchanged value passes. An active trigger always differs,
    # because the stored trigger was reset before the client's states arrived.
    # A state without a value field is the unset form, which reads as the
    # default without a conversion, so the wire comparison does not apply.
    if compare_wire and field is not None:
        if stored_state is not None and _wire_equal(state, stored_state):
            return CheckResult(None, value)
    elif _unchanged(value, previous):
        return CheckResult(None, value)

    # A disabled widget accepts no client input. `metadata` is the widget's
    # latest registration, so a widget whose own callback disables it still
    # keeps the interaction that ran the callback.
    if metadata.disabled:
        return CheckResult(_DISABLED, value)

    # The widget's own rules.
    violation: Violation | None = None
    validator = metadata.validator
    if validator is not None:
        try:
            violation = validator(ui_value, previous=previous, value=value)
        except Exception as exc:
            # Omit the exception message because it may quote the client value.
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            _LOGGER.warning(
                "The validator of widget %s raised %s (%s:%s), so its value was "
                "refused. This is a bug in Streamlit; please report it.",
                metadata.id,
                type(exc).__name__,
                frame.filename,
                frame.lineno,
            )
            return CheckResult(_UNREADABLE, value)
    return CheckResult(violation, value, changed=violation is None)


def log_violation(widget_id: str, violation: Violation, *, warned: set[str]) -> None:
    """Log a value a browser session dropped, without the value itself.

    - Under ``global.e2eTest``, logs every refusal at warning level without
      deduplicating, so the e2e parity gate sees each one.
    - For a kind a correct browser can cause in a sync race (``_RACE_KINDS``),
      logs at debug level without deduplicating.
    - For any other kind, logs at warning level once per widget, recording the
      widget in ``warned``, which the caller keeps per session.

    Parameters
    ----------
    widget_id : str
        The widget the value was sent for.
    violation : Violation
        Why the value was dropped.
    warned : set of str
        The widgets this session already warned about. It is updated in place.
    """
    if config.get_option("global.e2eTest"):
        log = _LOGGER.warning
    elif violation.kind in _RACE_KINDS:
        log = _LOGGER.debug
    elif widget_id in warned:
        return
    else:
        warned.add(widget_id)
        log = _LOGGER.warning
    # The detail holds wire field names and other facts, never the sent value.
    detail = "".join(f", {name}={fact}" for name, fact in violation.detail.items())
    log(
        "%s %s (%s%s). %s The value was dropped.",
        REFUSAL_LOG_MARKER,
        widget_id,
        violation.kind,
        detail,
        _EXPLANATIONS[violation.kind],
    )


def _unchanged(value: Any, previous: Any) -> bool:
    """Whether a deserialized value equals the stored one.

    A comparison that raises, such as one between two arrays, counts as a
    change.
    """
    try:
        return not bool(value != previous)
    except Exception:
        return False


def _wire_equal(sent: WidgetStateProto, stored: WidgetStateProto) -> bool:
    """Whether two states carry the same value on the wire.

    A missing value field and an empty array both mean empty, so they are equal.
    """
    sent_field = sent.WhichOneof("value")
    stored_field = stored.WhichOneof("value")
    if _is_empty_wire(sent, sent_field) and _is_empty_wire(stored, stored_field):
        return True
    if sent_field != stored_field or sent_field is None:
        return False
    return bool(getattr(sent, sent_field) == getattr(stored, sent_field))


def _is_empty_wire(state: WidgetStateProto, field: str | None) -> bool:
    """Whether a state carries no value: no field, or an empty array."""
    if field is None:
        return True
    return field.endswith("_array_value") and not getattr(state, field).data
