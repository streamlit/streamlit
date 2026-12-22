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

A browser sends ``WidgetState`` protos. Before any callback runs,
``SessionState`` checks the last entry a message holds for each widget, once,
against the metadata of the run that rendered the widget. A value for a widget
the session has no metadata for is left unchecked. ``check_client_value`` reports
a violation and never acts on it: a browser session drops the value.

The checks run in this order, and the first violation wins:

1. The wire field is one the widget accepts (``wrong_type``).
2. The widget's deserializer can read the value (``unreadable``).
3. An unchanged value passes.
4. The widget's own validator, ``WidgetMetadata.validator``.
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

_UNREADABLE: Final = Violation("unreadable")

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
) -> CheckResult:
    """Check one ``WidgetState`` a client sent against a widget's metadata.

    Never raises. If a validator raises, logs the exception without the client
    value and refuses the value as ``unreadable``.

    Parameters
    ----------
    state : WidgetState
        The state the client sent.
    metadata : WidgetMetadata
        The metadata of the run that rendered the widget.
    previous : Any
        The widget's stored value, deserialized. A value that equals it after
        deserializing is unchanged and passes.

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

    # An unchanged value passes. An active trigger always differs, because the
    # stored trigger was reset before the client's states arrived.
    if _unchanged(value, previous):
        return CheckResult(None, value)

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

    A refusal is logged at warning level, once per widget in ``warned``, which
    the caller keeps per session. Under ``global.e2eTest`` every refusal is
    logged and never deduplicated, so the e2e parity gate sees each one.

    Parameters
    ----------
    widget_id : str
        The widget the value was sent for.
    violation : Violation
        Why the value was dropped.
    warned : set of str
        The widgets this session already warned about. It is updated in place.
    """
    if not config.get_option("global.e2eTest"):
        if widget_id in warned:
            return
        warned.add(widget_id)
    # The detail holds wire field names and other facts, never the sent value.
    detail = "".join(f", {name}={fact}" for name, fact in violation.detail.items())
    _LOGGER.warning(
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
