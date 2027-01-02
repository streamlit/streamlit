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

import inspect
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Literal,
    NoReturn,
    TypeAlias,
    cast,
    overload,
)

from streamlit.dataframe_util import (
    DataFormat,
    OptionSequence,
    convert_anything_to_list,
    determine_data_format,
)
from streamlit.elements.lib import agent_spec
from streamlit.elements.lib.form_utils import current_form_id
from streamlit.elements.lib.layout_utils import (
    ButtonLikeSize,
    WidthWithoutContent,
    create_layout_config,
    get_button_like_size_proto,
)
from streamlit.elements.lib.policies import (
    check_widget_policies,
    maybe_raise_label_warnings,
)
from streamlit.elements.lib.utils import (
    Key,
    LabelVisibility,
    compute_and_register_element_id,
    get_label_visibility_proto_value,
    to_key,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitIncompatibleParametersError,
    StreamlitInvalidMinMaxError,
    StreamlitInvalidParameterTypeError,
    StreamlitValueAboveMaxError,
    StreamlitValueBelowMinError,
    StreamlitValueError,
    StreamlitValueOutOfRangeError,
)
from streamlit.proto.DateInput_pb2 import DateInput as DateInputProto
from streamlit.proto.DateTimeInput_pb2 import DateTimeInput as DateTimeInputProto
from streamlit.proto.TimeInput_pb2 import TimeInput as TimeInputProto
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.scriptrunner import ScriptRunContext, get_script_run_ctx
from streamlit.runtime.state import (
    BindOption,
    OnChangeMode,
    PersistStateOption,
    WidgetArgs,
    WidgetCallback,
    WidgetKwargs,
    get_session_state,
    register_widget,
    reset_refused_held_value,
    validate_on_change_mode,
    widget_checks,
)
from streamlit.runtime.state.session_state import MISSING_SESSION_STATE_VALUE
from streamlit.string_util import to_help_str
from streamlit.time_util import adjust_years

if TYPE_CHECKING:
    import numpy as np

    from streamlit.delta_generator import DeltaGenerator
    from streamlit.runtime.state.widget_checks import Violation

# Type for things that point to a specific time (even if a default time, though not None).
TimeValue: TypeAlias = time | datetime | str | Literal["now"]
DateTimeScalarValue: TypeAlias = datetime | date | time | str | Literal["now"]
DateTimeValue: TypeAlias = DateTimeScalarValue | None

# Type for things that point to a specific date (even if a default date, including None).
NullableScalarDateValue: TypeAlias = date | datetime | str | Literal["today"] | None

# The accepted input value for st.date_input. Can be a date scalar or a date range.
DateValue: TypeAlias = NullableScalarDateValue | Sequence[NullableScalarDateValue]

# Exact dates, weekdays, or list-likes accepted by enabled_dates / disabled_dates.
DateLike: TypeAlias = date | datetime | str
DateFilter: TypeAlias = OptionSequence[DateLike] | DateLike | Collection[DateLike]

# Dates accepted by quick_select_options: a single date, or a (start, end) pair
# for a range input.
DatePresetValue: TypeAlias = date | datetime | str | Literal["today"]
DateRangePresetValue: TypeAlias = (
    tuple[DatePresetValue, DatePresetValue] | list[DatePresetValue]
)
QuickSelectPresetValue: TypeAlias = DatePresetValue | DateRangePresetValue

# The return value of st.date_input.
DateWidgetRangeReturn: TypeAlias = tuple[()] | tuple[date] | tuple[date, date]
DateWidgetReturn: TypeAlias = date | DateWidgetRangeReturn | None

_WEEKDAY_NAME_TO_ISO: Final[dict[str, int]] = {
    "monday": 1,
    "tuesday": 2,
    "wednesday": 3,
    "thursday": 4,
    "friday": 5,
    "saturday": 6,
    "sunday": 7,
}
_ISO_WEEKDAY_TO_NAME: Final[dict[int, str]] = {
    value: name for name, value in _WEEKDAY_NAME_TO_ISO.items()
}
_DATE_FILTER_ACCEPTED_FORMS: Final[list[str]] = [
    "date",
    "datetime",
    "ISO string",
    '"today"',
    'weekday name ("monday" through "sunday")',
    "list-like of these",
]

DEFAULT_STEP_MINUTES: Final = 15
_SUPPORTED_DATE_FORMATS: Final = [
    "YYYY/MM/DD",
    "DD/MM/YYYY",
    "MM/DD/YYYY",
    "YYYY.MM.DD",
    "DD.MM.YYYY",
    "MM.DD.YYYY",
    "YYYY-MM-DD",
    "DD-MM-YYYY",
    "MM-DD-YYYY",
]
ALLOWED_DATE_FORMATS: Final = re.compile(
    "^(" + "|".join(re.escape(fmt) for fmt in _SUPPORTED_DATE_FORMATS) + ")$"
)
_DATETIME_LEGACY_FORMAT: Final = "%Y/%m/%d, %H:%M"
_DATETIME_ISO_FORMAT: Final = "%Y-%m-%dT%H:%M"
_DATETIME_ISO_FORMAT_WITH_SECONDS: Final = "%Y-%m-%dT%H:%M:%S"
_DEFAULT_MIN_BOUND_TIME: Final = time(hour=0, minute=0)
# Include seconds so sub-minute steps can select through the end of the day;
# minute-granular steps strip seconds during normalization.
_DEFAULT_MAX_BOUND_TIME: Final = time(hour=23, minute=59, second=59)

# The browser's wire layouts, which `validate` matches in full, so a trailing
# newline is refused. `[0-9]` keeps out other scripts' digits, which `\d`
# matches, and hours stop at 23, because Python 3.14's `fromisoformat` also
# reads hour 24. Seconds are optional at any `step`.
_ISO_DATE_RE: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_ISO_HOUR: Final = r"(?:[01][0-9]|2[0-3])"
_ISO_TIME_RE: Final = re.compile(rf"{_ISO_HOUR}:[0-9]{{2}}(?::[0-9]{{2}})?")
_ISO_DATETIME_RE: Final = re.compile(rf"{_ISO_DATE_RE.pattern}T{_ISO_TIME_RE.pattern}")

_NOT_ISO_DATE: Final = widget_checks.malformed("a date as YYYY-MM-DD")
_NOT_ISO_TIME: Final = widget_checks.malformed("a time as HH:MM or HH:MM:SS")
_NOT_ISO_DATETIME: Final = widget_checks.malformed(
    "a date and time as YYYY-MM-DDTHH:MM or YYYY-MM-DDTHH:MM:SS"
)


def _read_iso_date(text: str) -> date | Violation:
    """Read a date in the one layout the browser sends, ``YYYY-MM-DD``."""
    if _ISO_DATE_RE.fullmatch(text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            pass
    return _NOT_ISO_DATE


def _read_iso_time(text: str) -> time | Violation:
    """Read a time in a layout the browser sends, ``HH:MM`` or ``HH:MM:SS``."""
    if _ISO_TIME_RE.fullmatch(text):
        try:
            return time.fromisoformat(text)
        except ValueError:
            pass
    return _NOT_ISO_TIME


def _read_iso_datetime(text: str) -> datetime | Violation:
    """Read a naive date and time in a layout the browser sends.

    That is ``YYYY-MM-DDTHH:MM``, or ``YYYY-MM-DDTHH:MM:SS``.
    """
    if _ISO_DATETIME_RE.fullmatch(text):
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            pass
    return _NOT_ISO_DATETIME


def _validate_date_format(date_format: object) -> None:
    """Raise if ``format`` is not one of the supported Moment.js date strings."""
    if not isinstance(date_format, str):
        raise StreamlitInvalidParameterTypeError(
            "format",
            type(date_format).__name__,
            ["str"],
        )
    if not ALLOWED_DATE_FORMATS.match(date_format):
        raise StreamlitValueError(
            "format",
            [repr(fmt) for fmt in _SUPPORTED_DATE_FORMATS],
            detail=f"Provided value: {date_format!r}.",
        )


def _date_to_proto_string(value: date) -> str:
    """Serialize a date to ISO 8601 with a guaranteed four-digit year.

    ``strftime("%Y-...")`` does not zero-pad years below 1000 on Linux/glibc,
    but the frontend requires exactly four digits.
    """
    return f"{value.year:04d}-{value.month:02d}-{value.day:02d}"


def _step_includes_seconds(step: int) -> bool:
    """Whether ``step`` is not a whole number of minutes (seconds UI + wire)."""
    return step % 60 != 0


def _datetime_to_iso_string(value: datetime, *, include_seconds: bool = False) -> str:
    """Serialize a datetime to ISO 8601 with a guaranteed four-digit year."""
    base = f"{_date_to_proto_string(value)}T{value.hour:02d}:{value.minute:02d}"
    if include_seconds:
        return f"{base}:{value.second:02d}"
    return base


def _convert_timelike_to_time(value: TimeValue) -> time:
    if value == "now":
        # Preserve seconds but strip microseconds. Callers strip seconds
        # for minute-granular steps before ID computation and serialization.
        return datetime.now().time().replace(microsecond=0)

    if isinstance(value, str):
        try:
            return time.fromisoformat(value).replace(microsecond=0)
        except ValueError:
            try:
                return datetime.fromisoformat(value).time().replace(microsecond=0)
            except ValueError:
                # We throw an error below.
                pass

    if isinstance(value, datetime):
        return value.time().replace(microsecond=0, tzinfo=None)

    if isinstance(value, time):
        return value

    raise StreamlitInvalidParameterTypeError(
        "value",
        type(value).__name__,
        ["datetime", "time", "ISO string"],
    )


def _convert_datelike_to_date(
    value: NullableScalarDateValue,
) -> date:
    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    if value == "today":
        return datetime.now().date()

    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            try:
                return datetime.fromisoformat(value).date()
            except ValueError:
                # We throw an error below.
                pass

    raise StreamlitInvalidParameterTypeError(
        "value",
        type(value).__name__,
        ["date", "datetime", "ISO string", '"today"'],
    )


def _parse_date_value(value: DateValue) -> tuple[list[date] | None, bool]:
    if value is None:
        return None, False

    value_tuple: Sequence[NullableScalarDateValue]

    if isinstance(value, Sequence) and not isinstance(value, str):
        is_range = True
        value_tuple = value  # ty: ignore[invalid-assignment]
    else:
        is_range = False
        value_tuple = [cast("NullableScalarDateValue", value)]

    if len(value_tuple) not in {0, 1, 2}:
        raise StreamlitInvalidParameterTypeError(
            "value",
            type(value).__name__,
            ["date", "datetime", "sequence of 0 to 2 date or datetime values"],
        )

    parsed_dates = [_convert_datelike_to_date(v) for v in value_tuple]

    return parsed_dates, is_range


def _parse_min_date(
    min_value: NullableScalarDateValue,
    parsed_dates: Sequence[date] | None,
) -> date:
    parsed_min_date: date
    if isinstance(min_value, (datetime, date, str)):
        parsed_min_date = _convert_datelike_to_date(min_value)
    elif min_value is None:
        if parsed_dates:
            parsed_min_date = adjust_years(parsed_dates[0], years=-10)
        else:
            parsed_min_date = adjust_years(date.today(), years=-10)
    else:
        raise StreamlitInvalidParameterTypeError(
            "min_value",
            type(min_value).__name__,
            ["date", "datetime", "ISO string", "None"],
        )
    return parsed_min_date


def _parse_max_date(
    max_value: NullableScalarDateValue,
    parsed_dates: Sequence[date] | None,
) -> date:
    parsed_max_date: date
    if isinstance(max_value, (datetime, date, str)):
        parsed_max_date = _convert_datelike_to_date(max_value)
    elif max_value is None:
        if parsed_dates:
            parsed_max_date = adjust_years(parsed_dates[-1], years=10)
        else:
            parsed_max_date = adjust_years(date.today(), years=10)
    else:
        raise StreamlitInvalidParameterTypeError(
            "max_value",
            type(max_value).__name__,
            ["date", "datetime", "ISO string", "None"],
        )
    return parsed_max_date


_QUICK_SELECT_PARAM: Final = "quick_select_options"
_QUICK_SELECT_DATE_FORMS: Final[list[str]] = [
    "date",
    "datetime",
    "ISO string",
    '"today"',
]


def _is_date_sequence(value: object) -> bool:
    """Whether ``value`` is a sequence other than ``str``."""
    return isinstance(value, Sequence) and not isinstance(value, str)


def _quick_select_id_token(value: object) -> object:
    """Normalize a preset value for the element ID without ever raising.

    Creates a stable token for each preset, keeping its shape. Like ``value``,
    ``"today"`` stays symbolic so a keyless widget does not remount after
    midnight. Shape and date validation happen later, once the widget mode is
    known.
    """
    if _is_date_sequence(value):
        return tuple(_quick_select_id_token(v) for v in cast("Sequence[Any]", value))
    if isinstance(value, datetime):
        return _date_to_proto_string(value.date())
    if isinstance(value, date):
        return _date_to_proto_string(value)
    if isinstance(value, str):
        return value
    return type(value).__name__


def _quick_select_options_for_id(quick_select_options: object) -> str | None:
    """Normalize ``quick_select_options`` for the element ID without raising."""
    if quick_select_options is None:
        return None
    if quick_select_options is False:
        return "hidden"
    if not isinstance(quick_select_options, Mapping):
        return type(quick_select_options).__name__
    if not quick_select_options:
        # An empty mapping hides the row, like False.
        return "hidden"
    return repr(
        tuple(
            (str(label), _quick_select_id_token(preset))
            for label, preset in quick_select_options.items()
        )
    )


def _convert_quick_select_date(value: object, label: str) -> date:
    """Convert one preset date, naming ``quick_select_options`` and the label."""
    try:
        return _convert_datelike_to_date(cast("NullableScalarDateValue", value))
    except StreamlitInvalidParameterTypeError as exc:
        raise StreamlitInvalidParameterTypeError(
            _QUICK_SELECT_PARAM,
            type(value).__name__,
            _QUICK_SELECT_DATE_FORMS,
            detail=f"Could not parse {value!r} as a date in preset {label!r}.",
        ) from exc


def _parse_quick_select_options(
    quick_select_options: object,
    *,
    is_range: bool,
) -> tuple[DateInputProto.QuickSelectMode.ValueType, list[tuple[str, list[date]]]]:
    """Validate quick-select option labels, shapes, and date values.

    A preset that cannot be chosen because of bounds or availability is not an
    error; the frontend shows it disabled.
    """
    if quick_select_options is None:
        return DateInputProto.QuickSelectMode.DEFAULT, []
    if quick_select_options is False:
        return DateInputProto.QuickSelectMode.HIDDEN, []
    if not isinstance(quick_select_options, Mapping):
        raise StreamlitInvalidParameterTypeError(
            _QUICK_SELECT_PARAM,
            type(quick_select_options).__name__,
            ["None", "False", "Mapping of label to date or (start, end) dates"],
        )
    if not quick_select_options:
        return DateInputProto.QuickSelectMode.HIDDEN, []

    entries: list[tuple[str, list[date]]] = []
    for label, preset in quick_select_options.items():
        if not isinstance(label, str) or not label.strip():
            raise StreamlitValueError(
                _QUICK_SELECT_PARAM,
                ["non-empty string labels"],
                detail=f"Got the label {label!r}.",
            )
        if is_range:
            if not _is_date_sequence(preset) or len(preset) != 2:  # ty: ignore[invalid-argument-type]
                raise StreamlitValueError(
                    _QUICK_SELECT_PARAM,
                    ["a (start, end) pair of dates for each range preset"],
                    detail=(
                        f"Preset {label!r} has {preset!r}, but this date range "
                        "input needs a list or tuple of exactly two dates per "
                        "preset."
                    ),
                )
            dates = [_convert_quick_select_date(v, label) for v in preset]  # ty: ignore[not-iterable]
        else:
            if _is_date_sequence(preset):
                raise StreamlitValueError(
                    _QUICK_SELECT_PARAM,
                    ["a single date for each preset"],
                    detail=(
                        f"Preset {label!r} has {preset!r}, but this single date "
                        "input needs one date per preset."
                    ),
                )
            dates = [_convert_quick_select_date(preset, label)]
        entries.append((label, dates))

    return DateInputProto.QuickSelectMode.CUSTOM, entries


def _is_table_like(obj: object) -> bool:
    """Return whether ``obj`` is a dataframe-like or matrix-shaped value that
    cannot be used as a one-dimensional date filter.
    """
    return determine_data_format(obj) in {
        DataFormat.PANDAS_DATAFRAME,
        DataFormat.POLARS_DATAFRAME,
        DataFormat.POLARS_LAZYFRAME,
        DataFormat.MODIN_OBJECT,
        DataFormat.PYSPARK_OBJECT,
        DataFormat.SNOWPARK_OBJECT,
        DataFormat.SNOWPANDAS_OBJECT,
        DataFormat.DASK_OBJECT,
        DataFormat.XARRAY_DATASET,
        DataFormat.XARRAY_DATA_ARRAY,
        DataFormat.PYARROW_TABLE,
        DataFormat.NUMPY_MATRIX,
    }


def _convert_numpy_datetime64_to_date(value: object) -> date | None:
    """Convert a NumPy datetime64-like value to date, or return None if unsupported."""
    # pandas Timestamp is a datetime subclass and is handled elsewhere.
    if type(value).__name__ != "datetime64":
        return None
    try:
        # Prefer pandas when available: handles datetime64[ns] and DatetimeArray entries.
        import pandas as pd

        converted = pd.Timestamp(cast("np.datetime64", value)).date()
        return _as_real_calendar_date(converted)
    except Exception:
        try:
            text = str(value)
            return date.fromisoformat(text[:10])
        except ValueError:
            return None


def _invalid_date_filter_entry_error(
    param_name: str,
    entry: object,
) -> StreamlitInvalidParameterTypeError:
    return StreamlitInvalidParameterTypeError(
        param_name,
        type(entry).__name__,
        _DATE_FILTER_ACCEPTED_FORMS,
        detail=f"Could not parse {entry!r} as a date or weekday name.",
    )


def _as_real_calendar_date(value: object) -> date | None:
    """Return a concrete ``datetime.date``, or None for NaT / non-dates.

    Accepts ``date`` subclasses (for example pendulum ``Date`` or freezegun
    ``FakeDate``) by normalizing to ``datetime.date``. Rejects pandas ``NaT``,
    which claims to be a ``datetime`` / ``date`` but cannot format as ISO.
    """
    if isinstance(value, datetime):
        value = value.date()
    # NaT.date() is still NaT (a datetime impostor); stop before the format check.
    if isinstance(value, datetime) or not isinstance(value, date):
        return None
    try:
        return date(value.year, value.month, value.day)
    except (TypeError, ValueError, OverflowError):
        return None


def _parse_date_filter_entry(
    entry: object,
    param_name: str,
) -> tuple[date | None, int | None, bool]:
    """Parse one filter entry into ``(exact_date, weekday, is_today_literal)``.

    Exactly one of ``exact_date`` and ``weekday`` is set. ``is_today_literal``
    is True when the entry was the string ``"today"``.
    """
    if isinstance(entry, str):
        stripped = entry.strip()
        weekday = _WEEKDAY_NAME_TO_ISO.get(stripped.casefold())
        if weekday is not None:
            return None, weekday, False
        if stripped.casefold() == "today":
            return datetime.now().date(), None, True
        try:
            return _convert_datelike_to_date(stripped), None, False
        except StreamlitInvalidParameterTypeError as exc:
            raise _invalid_date_filter_entry_error(param_name, entry) from exc

    if isinstance(entry, (datetime, date)):
        converted = _as_real_calendar_date(entry)
        if converted is not None:
            return converted, None, False
        raise _invalid_date_filter_entry_error(param_name, entry)

    converted = _as_real_calendar_date(_convert_numpy_datetime64_to_date(entry))
    if converted is not None:
        return converted, None, False

    raise _invalid_date_filter_entry_error(param_name, entry)


@dataclass(frozen=True)
class _DateAvailability:
    """Normalized availability configuration for ``st.date_input``."""

    mode: DateInputProto.AvailabilityMode.ValueType
    # Resolved exact dates after materialization (including resolved "today").
    exact_dates: frozenset[date]
    weekdays: frozenset[int]
    # Element-ID tokens: exact dates as ISO strings, with "today" kept symbolic.
    id_exact_entries: tuple[str, ...]
    id_weekdays: tuple[int, ...]
    # Public parameter that produced this config; keys the element ID and agent report.
    param_name: Literal["enabled_dates", "disabled_dates"]

    def is_available(self, value: date) -> bool:
        """Return True when ``value`` is selectable under this configuration."""
        matches = value in self.exact_dates or value.isoweekday() in self.weekdays
        if self.mode == DateInputProto.AvailabilityMode.ALLOW:
            return matches
        if self.mode == DateInputProto.AvailabilityMode.BLOCK:
            return not matches
        return True

    def bounds_filtered(self, min_value: date, max_value: date) -> _DateAvailability:
        """Drop exact dates outside the min/max window for protobuf / agent use."""
        filtered = frozenset(d for d in self.exact_dates if min_value <= d <= max_value)
        return replace(self, exact_dates=filtered)

    def agent_report(self) -> list[str]:
        """Return the weekday names and in-window ISO dates the browser receives."""
        values = [_ISO_WEEKDAY_TO_NAME[day] for day in sorted(self.weekdays)]
        values.extend(_date_to_proto_string(d) for d in sorted(self.exact_dates))
        return values


def _normalize_date_filter(
    raw: DateFilter,
    param_name: Literal["enabled_dates", "disabled_dates"],
    mode: DateInputProto.AvailabilityMode.ValueType,
) -> _DateAvailability:
    """Materialize, validate, deduplicate, and sort a date filter parameter."""
    if inspect.isgenerator(raw):
        raise StreamlitInvalidParameterTypeError(
            param_name,
            type(raw).__name__,
            _DATE_FILTER_ACCEPTED_FORMS,
            detail=(
                "Generators are not accepted. Pass a list, tuple, set, Series, "
                "Index, or NumPy array instead."
            ),
        )

    # Scalars and builtin collections first so weekday lists never pay the
    # determine_data_format import/scan used to reject table-shaped values.
    if isinstance(raw, (str, date, datetime)):
        entries: list[object] = [raw]
    elif isinstance(raw, (list, tuple, set, frozenset)):
        entries = list(raw)
    elif _is_table_like(raw):
        raise StreamlitInvalidParameterTypeError(
            param_name,
            type(raw).__name__,
            _DATE_FILTER_ACCEPTED_FORMS,
            detail=(
                "DataFrames are not accepted. Pass a column as a Series, Index, "
                'or NumPy array instead (for example `df["date"]` or '
                '`df["date"].unique()`).'
            ),
        )
    else:
        entries = cast("list[object]", convert_anything_to_list(raw))

    exact_dates: set[date] = set()
    weekdays: set[int] = set()
    id_exact: set[str] = set()
    for entry in entries:
        exact, weekday, is_today = _parse_date_filter_entry(entry, param_name)
        if weekday is not None:
            weekdays.add(weekday)
        elif exact is not None:
            exact_dates.add(exact)
            id_exact.add("today" if is_today else _date_to_proto_string(exact))

    return _DateAvailability(
        mode=mode,
        exact_dates=frozenset(exact_dates),
        weekdays=frozenset(weekdays),
        id_exact_entries=tuple(sorted(id_exact)),
        id_weekdays=tuple(sorted(weekdays)),
        param_name=param_name,
    )


def _parse_date_availability(
    enabled_dates: DateFilter | None,
    disabled_dates: DateFilter | None,
) -> _DateAvailability | None:
    """Parse enabled_dates / disabled_dates into a single availability config."""
    if enabled_dates is not None and disabled_dates is not None:
        raise StreamlitIncompatibleParametersError(
            "enabled_dates",
            "disabled_dates",
        )

    if enabled_dates is not None:
        return _normalize_date_filter(
            enabled_dates,
            "enabled_dates",
            DateInputProto.AvailabilityMode.ALLOW,
        )

    if disabled_dates is not None:
        return _normalize_date_filter(
            disabled_dates,
            "disabled_dates",
            DateInputProto.AvailabilityMode.BLOCK,
        )

    return None


def _is_date_selectable(
    value: date,
    min_value: date,
    max_value: date,
    availability: _DateAvailability | None,
) -> bool:
    """True when ``value`` is inside bounds and allowed by availability."""
    if value < min_value or value > max_value:
        return False
    if availability is None:
        return True
    return availability.is_available(value)


def _resolve_today_to_selectable(
    today: date,
    min_value: date,
    max_value: date,
    availability: _DateAvailability | None,
) -> date | None:
    """Snap ``today`` to a selectable date: keep, else next, else previous, else None."""
    if _is_date_selectable(today, min_value, max_value, availability):
        return today

    # An exact-date-only allowlist can leave most of the window unavailable, so
    # pick from the list directly instead of walking day by day. Same rule:
    # next listed date, then previous; None if no listed date is in the window.
    if (
        availability is not None
        and availability.mode == DateInputProto.AvailabilityMode.ALLOW
        and not availability.weekdays
    ):
        in_window = [d for d in availability.exact_dates if min_value <= d <= max_value]
        if not in_window:
            return None
        later = [d for d in in_window if d > today]
        if later:
            return min(later)
        earlier = [d for d in in_window if d < today]
        if earlier:
            return max(earlier)
        return None  # pragma: no cover - today is the only listed date, returned above

    # Blocking every weekday makes the whole calendar empty; do not walk the
    # min/max window day by day (date.min..date.max is millions of checks).
    if (
        availability is not None
        and availability.mode == DateInputProto.AvailabilityMode.BLOCK
        and availability.weekdays >= frozenset(range(1, 8))
    ):
        return None

    candidate = _step_calendar_date(today, 1)
    while candidate is not None and candidate <= max_value:
        if _is_date_selectable(candidate, min_value, max_value, availability):
            return candidate
        candidate = _step_calendar_date(candidate, 1)

    candidate = _step_calendar_date(today, -1)
    while candidate is not None and candidate >= min_value:
        if _is_date_selectable(candidate, min_value, max_value, availability):
            return candidate
        candidate = _step_calendar_date(candidate, -1)

    return None


def _step_calendar_date(value: date, days: int) -> date | None:
    """Add ``days`` to ``value``, or ``None`` if that overflows ``date`` limits."""
    try:
        return value + timedelta(days=days)
    except OverflowError:
        return None


def _raise_unavailable_value_error(
    value: date,
    param_name: Literal["enabled_dates", "disabled_dates"],
    *,
    is_range: bool = False,
) -> NoReturn:
    """Raise when an explicit ``value`` is blocked by availability."""
    if is_range:
        raise StreamlitAPIException(
            f"The range `value` endpoint {value} is not selectable because of "
            f"`{param_name}`. "
            "Pass a range whose start and end are both selectable.",
            error_id="date-input-value-unavailable",
        )
    raise StreamlitAPIException(
        f"The `value` {value} is not selectable because of `{param_name}`. "
        'Pass a selectable date, or pass `value="today"` to snap to a '
        "selectable date instead of raising.",
        error_id="date-input-value-unavailable",
    )


def _apply_availability_to_parsed_values(
    parsed_values: _DateInputValues,
    availability: _DateAvailability | None,
    *,
    value_was_today: bool,
) -> _DateInputValues:
    """Snap or validate ``parsed_values.value`` against availability."""
    if availability is None:
        return parsed_values

    if value_was_today:
        today = parsed_values.value[0] if parsed_values.value else datetime.now().date()
        resolved = _resolve_today_to_selectable(
            today, parsed_values.min, parsed_values.max, availability
        )
        if resolved is None:
            return replace(
                parsed_values,
                value=None if not parsed_values.is_range else [],
            )
        return replace(parsed_values, value=[resolved])

    if not parsed_values.value:
        return parsed_values

    for entry in parsed_values.value:
        if not _is_date_selectable(
            entry, parsed_values.min, parsed_values.max, availability
        ):
            _raise_unavailable_value_error(
                entry,
                availability.param_name,
                is_range=parsed_values.is_range,
            )

    return parsed_values


def _normalize_time(value: time, *, keep_seconds: bool = False) -> time:
    """Return a time without microseconds or timezone info.

    Seconds are stripped unless ``keep_seconds`` is true (sub-minute steps).
    """
    if keep_seconds:
        return value.replace(microsecond=0, tzinfo=None)
    return value.replace(second=0, microsecond=0, tzinfo=None)


def _normalize_datetime_value(
    value: datetime, *, keep_seconds: bool = False
) -> datetime:
    """Return a datetime without microseconds or timezone info.

    Seconds are stripped unless ``keep_seconds`` is true (sub-minute steps).
    """
    if value.tzinfo is not None:
        value = value.replace(tzinfo=None)
    if keep_seconds:
        return value.replace(microsecond=0)
    return value.replace(second=0, microsecond=0)


def _combine_date_time(
    component_date: date,
    component_time: time,
    *,
    keep_seconds: bool = False,
) -> datetime:
    """Combine a date and time into a normalized datetime."""
    return datetime.combine(
        component_date, _normalize_time(component_time, keep_seconds=keep_seconds)
    )


def _try_parse_datetime_with_format(value: str, fmt: str) -> datetime | None:
    """Try to parse a datetime string with a specific format."""
    try:
        return datetime.strptime(value, fmt)
    except ValueError:
        return None


def _convert_datetimelike_to_datetime(
    value: DateTimeScalarValue,
    *,
    fallback_date: date,
    fallback_time: time,
    keep_seconds: bool = False,
) -> datetime:
    """Convert supported datetime inputs into a normalized datetime."""
    fallback_time = _normalize_time(fallback_time, keep_seconds=keep_seconds)

    if value == "now":
        return _normalize_datetime_value(datetime.now(), keep_seconds=keep_seconds)

    if isinstance(value, datetime):
        return _normalize_datetime_value(value, keep_seconds=keep_seconds)

    if isinstance(value, date) and not isinstance(value, datetime):
        return _combine_date_time(value, fallback_time, keep_seconds=keep_seconds)

    if isinstance(value, time):
        return _combine_date_time(fallback_date, value, keep_seconds=keep_seconds)

    if isinstance(value, str):
        stripped_value = value.strip()

        try:
            parsed_dt = datetime.fromisoformat(stripped_value)
            return _normalize_datetime_value(parsed_dt, keep_seconds=keep_seconds)
        except ValueError:
            pass

        for fmt in (
            "%Y/%m/%d %H:%M",
            "%Y/%m/%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y-%m-%d %H:%M:%S",
        ):
            maybe_parsed_dt = _try_parse_datetime_with_format(stripped_value, fmt)
            if maybe_parsed_dt is not None:
                return _normalize_datetime_value(
                    maybe_parsed_dt, keep_seconds=keep_seconds
                )

        try:
            parsed_date = date.fromisoformat(stripped_value)
            return _combine_date_time(
                parsed_date, fallback_time, keep_seconds=keep_seconds
            )
        except ValueError:
            pass

        try:
            parsed_time = time.fromisoformat(stripped_value)
            return _combine_date_time(
                fallback_date, parsed_time, keep_seconds=keep_seconds
            )
        except ValueError:
            pass

    raise StreamlitInvalidParameterTypeError(
        "value",
        type(value).__name__,
        ["datetime", "date", "time", "ISO string", '"now"'],
    )


def _default_min_datetime(base_date: date) -> datetime:
    return _combine_date_time(
        adjust_years(base_date, years=-10), _DEFAULT_MIN_BOUND_TIME
    )


def _default_max_datetime(base_date: date, *, keep_seconds: bool = False) -> datetime:
    return _combine_date_time(
        adjust_years(base_date, years=10),
        _DEFAULT_MAX_BOUND_TIME,
        keep_seconds=keep_seconds,
    )


def _datetime_to_proto_string(value: datetime, *, include_seconds: bool = False) -> str:
    normalized = _normalize_datetime_value(value, keep_seconds=include_seconds)
    return _datetime_to_iso_string(normalized, include_seconds=include_seconds)


@dataclass(frozen=True)
class _DateTimeInputValues:
    value: datetime | None
    min: datetime
    max: datetime

    @classmethod
    def from_raw_values(
        cls,
        value: DateTimeValue,
        min_value: DateTimeValue,
        max_value: DateTimeValue,
        *,
        keep_seconds: bool = False,
    ) -> _DateTimeInputValues:
        parsed_value = (
            None
            if value is None
            else _convert_datetimelike_to_datetime(
                value,
                fallback_date=date.today(),
                fallback_time=_DEFAULT_MIN_BOUND_TIME,
                keep_seconds=keep_seconds,
            )
        )

        base_date_for_bounds = (
            parsed_value.date() if parsed_value is not None else date.today()
        )

        parsed_min = (
            _default_min_datetime(base_date_for_bounds)
            if min_value is None
            else _convert_datetimelike_to_datetime(
                min_value,
                fallback_date=base_date_for_bounds,
                fallback_time=_DEFAULT_MIN_BOUND_TIME,
                keep_seconds=keep_seconds,
            )
        )

        parsed_max = (
            _default_max_datetime(base_date_for_bounds, keep_seconds=keep_seconds)
            if max_value is None
            else _convert_datetimelike_to_datetime(
                max_value,
                fallback_date=base_date_for_bounds,
                fallback_time=_DEFAULT_MAX_BOUND_TIME,
                keep_seconds=keep_seconds,
            )
        )

        return cls(
            value=parsed_value,
            min=parsed_min,
            max=parsed_max,
        )

    def __post_init__(self) -> None:
        if self.min > self.max:
            raise StreamlitInvalidMinMaxError(self.min, self.max)

        if self.value is not None:
            if self.value < self.min:
                raise StreamlitValueBelowMinError(self.value, self.min)
            if self.value > self.max:
                raise StreamlitValueAboveMaxError(self.value, self.max)


@dataclass(frozen=True)
class _DateInputValues:
    value: Sequence[date] | None
    is_range: bool
    max: date
    min: date

    @classmethod
    def from_raw_values(
        cls,
        value: DateValue,
        min_value: NullableScalarDateValue,
        max_value: NullableScalarDateValue,
    ) -> _DateInputValues:
        parsed_value, is_range = _parse_date_value(value=value)
        parsed_min = _parse_min_date(
            min_value=min_value,
            parsed_dates=parsed_value,
        )
        parsed_max = _parse_max_date(
            max_value=max_value,
            parsed_dates=parsed_value,
        )

        if value == "today":
            v = cast("list[date]", parsed_value)[0]
            if v < parsed_min:
                parsed_value = [parsed_min]
            if v > parsed_max:
                parsed_value = [parsed_max]

        return cls(
            value=parsed_value,
            is_range=is_range,
            min=parsed_min,
            max=parsed_max,
        )

    def __post_init__(self) -> None:
        if self.min > self.max:
            raise StreamlitInvalidMinMaxError(self.min, self.max)

        if self.value:
            start_value = self.value[0]
            end_value = self.value[-1]

            if start_value < self.min:
                raise StreamlitValueBelowMinError(start_value, self.min)
            if end_value > self.max:
                raise StreamlitValueAboveMaxError(end_value, self.max)


@dataclass
class DateTimeInputSerde:
    value: datetime | None
    min: datetime
    max: datetime
    step: int = 900

    @property
    def _include_seconds(self) -> bool:
        return _step_includes_seconds(self.step)

    def validate(
        self, ui_value: Sequence[str] | None, **_kwargs: Any
    ) -> Violation | None:
        """Refuse what the browser never sends.

        The browser sends ``[]`` or one ``YYYY-MM-DDTHH:MM`` within the bounds,
        adding ``:SS`` for a sub-minute ``step``. Either layout passes at any step.
        """
        if ui_value is None:
            return None
        violation = widget_checks.item_count(ui_value, allowed=(0, 1))
        if violation is not None or not ui_value:
            # `[]` reads as the default.
            return violation
        parsed = _read_iso_datetime(ui_value[0])
        if isinstance(parsed, widget_checks.Violation):
            return parsed
        return widget_checks.within(parsed, self.min, self.max)

    def deserialize(self, ui_value: list[str] | None) -> datetime | None:
        # Pass an invalid value through instead of returning the default. The
        # boundary check skips unchanged values, so a default that equals the
        # stored value would hide the refusal.
        # URL values may use the legacy layout, and URL seeding validates
        # them after serializing them again.
        if ui_value is None or len(ui_value) == 0:
            return self.value
        # Prefer seconds when present so sub-minute steps round-trip.
        for fmt in (
            _DATETIME_ISO_FORMAT_WITH_SECONDS,
            _DATETIME_ISO_FORMAT,
            _DATETIME_LEGACY_FORMAT,
        ):
            try:
                return _normalize_datetime_value(
                    datetime.strptime(ui_value[0], fmt),
                    keep_seconds=self._include_seconds,
                )
            except ValueError:
                continue
        # Leave the value out of the message, which a log line may quote.
        raise ValueError("Unable to parse the date and time.")

    def serialize(self, v: datetime | None) -> list[str]:
        if v is None:
            return []
        return [_datetime_to_proto_string(v, include_seconds=self._include_seconds)]


@dataclass
class TimeInputSerde:
    value: time | None
    step: int = 900

    @property
    def _wire_fmt(self) -> str:
        return "%H:%M:%S" if _step_includes_seconds(self.step) else "%H:%M"

    def validate(self, ui_value: str | None, **_kwargs: Any) -> Violation | None:
        """Refuse a time that is not ``HH:MM`` or ``HH:MM:SS``, for any ``step``."""
        if ui_value is None:
            return None
        parsed = _read_iso_time(ui_value)
        return parsed if isinstance(parsed, widget_checks.Violation) else None

    def deserialize(self, ui_value: str | None) -> time | None:
        # Pass an invalid value through instead of returning the default. The
        # boundary check skips unchanged values, so a default that equals the
        # stored value would hide the refusal.
        if ui_value is None:
            return self.value
        # Try HH:MM:SS first (sub-minute step), fall back to HH:MM for backward compat.
        # TODO(query-params): URL values that don't align to the step
        # (e.g., ?time=14:37 with step=900) are accepted as-is.
        # Consider snapping to the nearest valid step for consistency
        # with the UI. See also SliderSerde.deserialize.
        try:
            parsed = datetime.strptime(ui_value, "%H:%M:%S").time()
        except ValueError:
            try:
                parsed = datetime.strptime(ui_value, "%H:%M").time()
            except ValueError:
                # Leave the value out of the message, which a log line may quote.
                raise ValueError("Unable to parse the time.") from None
        # Strip seconds when step is minute-granular so the returned value is
        # consistent regardless of how the value arrived (query-param, session state).
        if not _step_includes_seconds(self.step):
            parsed = parsed.replace(second=0, microsecond=0)
        return parsed

    def serialize(self, v: datetime | time | None) -> str | None:
        if v is None:
            return None
        if isinstance(v, datetime):
            v = v.time()
        return time.strftime(v, self._wire_fmt)


def _to_date(v: date) -> date:
    """Convert datetime to date for comparison.

    st.date_input can receive datetime values from session_state. Since datetime
    is a subclass of date, isinstance(v, date) returns True, but datetime and date
    objects cannot be directly compared with < or >. This helper normalizes the
    value for safe comparison with date bounds.
    """
    return v.date() if isinstance(v, datetime) else v


def _is_date_range_session_value(value: object) -> bool:
    """True for list/tuple range values from Session State (not strings)."""
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes))


def _validate_date_value(
    current_value: DateWidgetReturn,
    parsed_values: _DateInputValues,
    has_explicit_bounds: bool,
) -> tuple[DateWidgetReturn, bool]:
    """Validate current value against min/max bounds and reset if needed.

    Only validates when has_explicit_bounds is True (user provided min_value or max_value).
    This avoids incorrectly resetting values against computed default bounds.

    Parameters
    ----------
    current_value : DateWidgetReturn
        The current value of the date input widget. Can be a single date, a tuple of
        dates (for range mode), or None.
    parsed_values : _DateInputValues
        Parsed configuration containing min, max, default value, and whether the widget
        is in range mode.
    has_explicit_bounds : bool
        Whether the user explicitly provided min_value or max_value. If False, validation
        is skipped to avoid resetting against computed default bounds.

    Returns
    -------
    tuple[DateWidgetReturn, bool]
        A tuple of (validated_value, was_reset) where validated_value is either the
        original value (if valid) or the default value (if reset was needed), and
        was_reset indicates whether a reset occurred.
    """
    value_needs_reset = False

    if current_value is None or not has_explicit_bounds:
        return current_value, value_needs_reset

    # Range Session State may be a list or tuple; single inputs are a date.
    if (
        parsed_values.is_range
        and _is_date_range_session_value(current_value)
        and len(cast("Sequence[object]", current_value)) > 0
    ):
        range_value = cast("Sequence[object]", current_value)
        # Non-date endpoints (e.g. ISO strings) can't be compared to min/max;
        # reset before bound checks so we never raise TypeError. ``datetime`` /
        # Timestamp are date subclasses and still go through ``_to_date``.
        if not all(isinstance(d, date) for d in range_value):
            value_needs_reset = True
        else:
            # For range mode, check if any date in the range is outside bounds.
            date_endpoints = cast("Sequence[date]", range_value)
            start_date = date_endpoints[0]
            end_date = date_endpoints[-1] if len(date_endpoints) > 1 else start_date
            if (
                _to_date(start_date) < parsed_values.min
                or _to_date(end_date) > parsed_values.max
            ):
                value_needs_reset = True
    elif not parsed_values.is_range and isinstance(current_value, date):
        # For single date mode. Use _to_date to handle datetime values from session_state.
        if (
            _to_date(current_value) < parsed_values.min
            or _to_date(current_value) > parsed_values.max
        ):
            value_needs_reset = True
    else:
        # Type mismatch: widget mode doesn't match current value type (e.g., range mode
        # with a single date value or single mode with a tuple). Reset to match the mode.
        value_needs_reset = True

    if not value_needs_reset:
        return current_value, value_needs_reset

    return _default_date_widget_return(parsed_values), True


def _default_date_widget_return(parsed_values: _DateInputValues) -> DateWidgetReturn:
    if parsed_values.value is None or len(parsed_values.value) == 0:
        return () if parsed_values.is_range else None
    if not parsed_values.is_range:
        return parsed_values.value[0]
    return cast("DateWidgetReturn", tuple(parsed_values.value))


def _validate_date_availability(
    current_value: DateWidgetReturn,
    parsed_values: _DateInputValues,
    availability: _DateAvailability | None,
) -> tuple[DateWidgetReturn, bool]:
    """Reset the current value when it is unavailable under the current config.

    Runs even when min/max were not explicitly set, unlike bounds validation.
    """
    if availability is None or current_value is None:
        return current_value, False

    dates_to_check: tuple[date, ...]
    if parsed_values.is_range and _is_date_range_session_value(current_value):
        range_value = cast("Sequence[object]", current_value)
        if len(range_value) == 0:
            return current_value, False
        # Non-date endpoints (e.g. ISO strings) can't be checked; reset like
        # the single-date type-mismatch branch. ``datetime`` / Timestamp are
        # subclasses of ``date``, so they pass this guard and still need
        # ``_to_date`` for exact_dates membership.
        if not all(isinstance(d, date) for d in range_value):
            return _default_date_widget_return(parsed_values), True
        dates_to_check = tuple(_to_date(cast("date", d)) for d in range_value)
    elif not parsed_values.is_range and isinstance(current_value, date):
        dates_to_check = (_to_date(current_value),)
    else:
        # Stored value doesn't match the widget mode (e.g. a tuple for a
        # single-date widget); reset to the default.
        return _default_date_widget_return(parsed_values), True

    if all(availability.is_available(d) for d in dates_to_check):
        return current_value, False

    return _default_date_widget_return(parsed_values), True


def _validate_datetime_value(
    current_value: datetime | None,
    parsed_values: _DateTimeInputValues,
    has_explicit_bounds: bool,
) -> tuple[datetime | None, bool]:
    """Validate current datetime value against min/max bounds and determine if reset is needed.

    Only validates when has_explicit_bounds is True (user provided min_value or max_value).
    This avoids incorrectly determining if reset is needed against computed default bounds.

    Parameters
    ----------
    current_value : datetime | None
        The current value of the datetime input widget.
    parsed_values : _DateTimeInputValues
        Parsed configuration containing min, max, and default value.
    has_explicit_bounds : bool
        Whether the user explicitly provided min_value or max_value. If False, validation
        is skipped to avoid resetting against computed default bounds.

    Returns
    -------
    tuple[datetime | None, bool]
        A tuple of (validated_value, was_reset) where validated_value is either the
        original value (if valid) or the default value (if reset was needed), and
        was_reset indicates whether a reset occurred.
    """
    if current_value is None or not has_explicit_bounds:
        return current_value, False

    if current_value < parsed_values.min or current_value > parsed_values.max:
        return parsed_values.value, True

    return current_value, False


@dataclass
class DateInputSerde:
    value: _DateInputValues
    availability: _DateAvailability | None = None

    @staticmethod
    def _parse_date(value: str) -> date:
        """Parse a date string in ISO (YYYY-MM-DD) or legacy (YYYY/MM/DD) format."""
        for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
            try:
                return datetime.strptime(value, fmt).date()
            except ValueError:
                continue
        # Leave the value out of the message, which a log line may quote.
        raise ValueError("Unable to parse the date.")

    def validate(
        self, ui_value: Sequence[str] | None, **_kwargs: Any
    ) -> Violation | None:
        """Refuse what the browser never sends.

        The browser sends ``YYYY-MM-DD`` dates within the bounds that
        ``enabled_dates`` and ``disabled_dates`` leave available:

        - A single input sends no date or one date.
        - A range sends no date, its start, or both ends in order.

        Dates between a range's ends may be unavailable.
        """
        if ui_value is None:
            return None
        violation = widget_checks.item_count(
            ui_value, allowed=(0, 1, 2) if self.value.is_range else (0, 1)
        )
        if violation is not None:
            return violation
        dates: list[date] = []
        for text in ui_value:
            parsed = _read_iso_date(text)
            if isinstance(parsed, widget_checks.Violation):
                return parsed
            violation = widget_checks.within(parsed, self.value.min, self.value.max)
            if violation is not None:
                return violation
            if self.availability is not None and not self.availability.is_available(
                parsed
            ):
                return widget_checks.Violation(
                    "unavailable",
                    MappingProxyType({"parameter": self.availability.param_name}),
                )
            dates.append(parsed)
        return widget_checks.ordered(dates)

    def deserialize(self, ui_value: Any) -> DateWidgetReturn:
        # Pass an invalid value through instead of returning the default. The
        # boundary check skips unchanged values, so a default that equals the
        # stored value would hide the refusal.
        # Text in neither layout raises a ValueError. The legacy layout is
        # read for URL values, which URL seeding validates after serializing
        # them again.
        return_value: Sequence[date] | None
        if ui_value is not None:
            return_value = tuple(self._parse_date(v) for v in ui_value)
        else:
            return_value = self.value.value

        if return_value is None or len(return_value) == 0:
            return () if self.value.is_range else None

        if not self.value.is_range:
            return return_value[0]
        return cast("DateWidgetReturn", tuple(return_value))

    def serialize(self, v: DateWidgetReturn) -> list[str]:
        if v is None:
            return []

        to_serialize = list(v) if isinstance(v, Sequence) else [v]
        return [_date_to_proto_string(d) for d in to_serialize]  # ty: ignore[invalid-argument-type]


class TimeWidgetsMixin:
    @overload
    def time_input(
        self,
        label: str,
        value: TimeValue = "now",
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        step: int | timedelta = timedelta(minutes=DEFAULT_STEP_MINUTES),
        format: Literal["12h", "24h", "localized"] = "24h",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> time:
        pass

    @overload
    def time_input(
        self,
        label: str,
        value: None = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        step: int | timedelta = timedelta(minutes=DEFAULT_STEP_MINUTES),
        format: Literal["12h", "24h", "localized"] = "24h",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> time | None:
        pass

    @gather_metrics("time_input")
    def time_input(
        self,
        label: str,
        value: TimeValue | None = "now",
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        step: int | timedelta = timedelta(minutes=DEFAULT_STEP_MINUTES),
        format: Literal["12h", "24h", "localized"] = "24h",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> time | None:
        r"""Display a time input widget.

        Parameters
        ----------
        label : str
            A short label explaining to the user what this time input is for.
            The label can optionally contain GitHub-flavored Markdown of the
            following types: Bold, Italics, Strikethroughs, Inline Code, Links,
            and Images. Images display like icons, with a max height equal to
            the font height.

            Unsupported Markdown elements are unwrapped so only their children
            (text contents) render. Common block-level Markdown (headings,
            lists, blockquotes) is automatically escaped and displays as
            literal text in labels.

            See the ``body`` parameter of |st.markdown|_ for additional,
            supported Markdown directives.

            For accessibility reasons, you should never set an empty label, but
            you can hide it with ``label_visibility`` if needed. In the future,
            we may disallow empty labels by raising an exception.

            .. |st.markdown| replace:: ``st.markdown``
            .. _st.markdown: https://docs.streamlit.io/develop/api-reference/text/st.markdown

        value : "now", datetime.time, datetime.datetime, str, or None
            The value of this widget when it first renders. This can be one of
            the following:

            - ``"now"`` (default): The widget initializes with the current time.
            - A ``datetime.time`` or ``datetime.datetime`` object: The widget
              initializes with the given time, ignoring any date if included.
            - An ISO-formatted time (hh:mm[:ss[.ffffff]]) or datetime
              (YYYY-MM-DD hh:mm[:ss]) string: The widget initializes with the
              given time, ignoring any date if included.
            - ``None``: The widget initializes with no time and returns
              ``None`` until the user selects a time.

            Users can only clear the widget if you pass ``value=None``. To
            prefill a clearable widget, set its value through Session State
            using ``key``.

            Any seconds in the initial value are only preserved in the returned
            ``datetime.time`` when ``step`` is not a whole number of minutes
            (``step % 60 != 0``). With the default step, seconds are stripped
            from the initial value.

        key : str, int, or None
            An optional string or integer to use as the unique key for
            the widget. If this is ``None`` (default), a key will be
            generated for the widget based on the values of the other
            parameters. No two widgets may have the same key. Assigning
            a key stabilizes the widget's identity and preserves its
            state across reruns even when other parameters change.

            .. note::
               Changing ``step`` resets the widget even when a key is
               provided, because it constrains valid values.

            A key lets you read or update the widget's value via
            ``st.session_state[key]``. For more details, see `Widget
            behavior <https://docs.streamlit.io/develop/concepts/architecture/widget-behavior>`_.

            Additionally, if ``key`` is provided, it will be used as a
            CSS class name prefixed with ``st-key-``.

        help : str or None
            A tooltip that gets displayed next to the widget label. Streamlit
            only displays the tooltip when ``label_visibility="visible"``. If
            this is ``None`` (default), no tooltip is displayed.

            The tooltip can optionally contain GitHub-flavored Markdown,
            including the Markdown directives described in the ``body``
            parameter of ``st.markdown``.

        on_change : callable, "rerun", "ignore", or None
            How the time input should respond to value changes. This controls
            whether or not Streamlit reruns the app when the user interacts
            with the time input. ``on_change`` can be one of the following:

            - ``"rerun"`` (default): Streamlit will rerun the app when the
              user commits a new value (pressing Enter, blurring the field,
              pressing the up or down arrow keys, pasting a valid time, or
              clearing the value).

            - ``"ignore"``: Streamlit will not rerun the app when the user
              commits a new value. The time input still updates in the UI.
              The new value is available on the next rerun triggered by
              something else, such as another widget interaction. Ignored
              commits are held in the browser and are lost if the page is
              refreshed before that rerun, unless ``bind="query-params"``
              is set (see ``bind``). Inside ``st.form``, this has no
              effect: the form already defers all commits until submit.

            - A ``callable``: Streamlit will rerun the app and execute the
              ``callable`` as a callback function before the rest of the app.

            - ``None``: This is the same as ``on_change="rerun"``. This value
              exists for backwards compatibility and shouldn't be used.

        args : list or tuple
            An optional list or tuple of args to pass to the callback.

        kwargs : dict
            An optional dict of kwargs to pass to the callback.

        disabled : bool
            An optional boolean that disables the time input if set to
            ``True``. The default is ``False``.

        required : bool
            An optional boolean that requires a non-empty value if set to
            ``True``. The default is ``False``. If this is ``True``, empty
            values (``None``) cannot be submitted.

            Outside a form, clearing the field does not rerun the app, and
            the last committed value is kept. Inside a form, submission is
            blocked until the field has a value. The widget still returns
            its default value until the user provides input.

            ``required=True`` does not change the widget's default. A
            time input still starts at the current time unless you pass
            ``value=None``. Use ``value=None`` together with
            ``required=True`` for an empty required field.

            .. note::
               This check runs in the user's browser and can be bypassed.
               If requiredness is security-relevant, you must also check the
               value on the server (in your app code) after it is submitted.

        label_visibility : "visible", "hidden", or "collapsed"
            The visibility of the label. The default is ``"visible"``. If this
            is ``"hidden"``, Streamlit displays an empty spacer instead of the
            label, which can help keep the widget aligned with other widgets.
            If this is ``"collapsed"``, Streamlit displays no label or spacer.

        step : int or timedelta
            Controls which time components are displayed in the widget. This
            defaults to ``900`` (15 minutes). You can also pass a
            ``datetime.timedelta`` object. The value must be between 1
            second and 23 hours.

            - If ``step`` is divisible by 60: hour and minute components
              are shown. Arrow keys snap to the nearest step boundary.
            - Otherwise (``step`` is not a whole number of minutes,
              i.e. ``step % 60 != 0``): hour, minute, and second
              components are shown, and the returned ``datetime.time``
              includes seconds. Arrow keys snap to the nearest step
              boundary across the full time value.

            Any valid time may be entered regardless of the step value. Step
            does not restrict or snap the entered value.

        format : "12h", "24h", or "localized"
            Controls whether the hour is displayed in 12-hour or 24-hour
            format. Defaults to ``"24h"``.

            - ``"24h"`` (default): hours are displayed from 0 to 23.
            - ``"12h"``: hours are displayed from 1 to 12 with an AM/PM
              indicator.
            - ``"localized"``: the format is determined by the user's
              browser locale (may be 12-hour or 24-hour depending on
              the locale).

            The ``format`` setting is a display preference only and does
            not affect the returned ``datetime.time`` value, which always
            uses 24-hour representation.

        width : "stretch" or int
            The width of the time input widget. This can be one of the following:

            - ``"stretch"`` (default): The width of the widget matches the
              width of the parent container.
            - An integer specifying the width in pixels: The widget has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the widget matches the width
              of the parent container.

        size : "small", "medium", "large", or None
            The size preset of the input control. This sets the control's
            height, padding, and icon sizes, and the height of any dropdown
            menu items. The label and font size don't change. This can be one
            of the following:

            - ``None`` (default): The control renders at ``"large"``.
            - ``"small"``: A 1.5rem (24px) tall control for dense layouts.
            - ``"medium"``: A 2rem (32px) tall control.
            - ``"large"``: A 2.5rem (40px) tall control.

            Each size matches the height of a button with the same ``size``,
            so inputs and buttons line up in a horizontal container.

        bind : "query-params" or None
            Binding mode for syncing the widget's value with a URL query
            parameter. If this is ``None`` (default), the widget's value
            is not synced to the URL. When this is set to
            ``"query-params"``, changes to the widget update the URL, and
            the widget can be initialized or updated through a query
            parameter in the URL. This requires ``key`` to be set. The
            key is used as the query parameter name.

            When the widget's value equals its default, the query
            parameter is removed from the URL to keep it clean. A bound
            query parameter can't be set or deleted through
            ``st.query_params``; it can only be programmatically changed
            through ``st.session_state``.

            Times use HH:MM format in the URL (HH:MM:SS when ``step`` has
            a sub-minute component). Invalid query parameter values are
            ignored and removed from the URL. If ``value``
            is ``None``, an empty query parameter (e.g., ``?my_key=``)
            clears the widget.

            When ``on_change="ignore"``, the URL is updated as soon as the
            value is committed (Enter, blur, arrow keys, pasting a valid
            time, or clearing the value); typing a segment alone does not
            update it. As with widgets inside a form, the URL can show a
            value that Python hasn't received yet. Python receives the
            new value on the next rerun, so a page load or share uses the
            updated URL value.

        persist_state : "page", "session", or None
            How long to preserve the widget's value when it isn't rendered.
            If this is ``None`` (default), the value is lost when the widget
            stops being rendered or the user switches pages. If this is
            ``"page"``, the value is preserved only while the user stays on the
            page where the widget is defined (for example, while the widget is
            conditionally hidden); it is discarded on a page switch and is not
            restored if the user returns to the page. If this is ``"session"``,
            the value is preserved for the entire session, including across
            page switches, so it returns when the user navigates back. This
            requires ``key`` to be set. If ``bind="query-params"`` is also set,
            the binding takes precedence: the value is stored in the URL, so it
            persists across page switches regardless of the ``persist_state``
            scope.

        Returns
        -------
        datetime.time or None
            The current value of the time input widget or ``None`` if no time has been
            selected.

        Examples
        --------
        **Example 1: Basic usage**

        >>> from datetime import time
        >>> import streamlit as st
        >>>
        >>> t = st.time_input("Set an alarm for", time(8, 45))
        >>> st.write("Alarm is set for", t)

        .. output::
           https://doc-time-input.streamlit.app/
           height: 260px

        **Example 2: Empty initial value**

        To initialize an empty time input, use ``None`` as the value:

        >>> import streamlit as st
        >>>
        >>> t = st.time_input("Set an alarm for", value=None)
        >>> st.write("Alarm is set for", t)

        .. output::
           https://doc-time-input-empty.streamlit.app/
           height: 260px

        """
        ctx = get_script_run_ctx()
        return self._time_input(
            label=label,
            value=value,
            key=key,
            help=help,
            on_change=on_change,
            args=args,
            kwargs=kwargs,
            disabled=disabled,
            required=required,
            label_visibility=label_visibility,
            step=step,
            format=format,
            width=width,
            size=size,
            bind=bind,
            persist_state=persist_state,
            ctx=ctx,
        )

    def _time_input(
        self,
        label: str,
        value: TimeValue | None = "now",
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        step: int | timedelta = timedelta(minutes=DEFAULT_STEP_MINUTES),
        format: Literal["12h", "24h", "localized"] = "24h",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
        ctx: ScriptRunContext | None = None,
    ) -> time | None:
        key = to_key(key)
        size_proto = get_button_like_size_proto(size)
        on_change_callback = validate_on_change_mode(
            on_change,
            supported_modes=("rerun", "ignore"),
        )

        check_widget_policies(
            self.dg,
            key,
            on_change_callback,
            default_value=value if value != "now" else None,
        )
        label = maybe_raise_label_warnings(label, label_visibility)

        parsed_time: time | None
        parsed_time = None if value is None else _convert_timelike_to_time(value)

        # Strip seconds for minute-granular steps before ID computation so
        # the widget identity stays stable when value carries live seconds
        # (e.g. value=datetime.now()). For sub-minute steps, seconds are
        # meaningful and a stable key should be provided for dynamic values.
        _step_secs = (
            int(step.total_seconds())
            if isinstance(step, timedelta)
            else step
            if isinstance(step, int)
            else 0  # Invalid type; validation raises below.
        )
        if (
            parsed_time is not None
            and _step_secs > 0
            and not _step_includes_seconds(_step_secs)
        ):
            parsed_time = parsed_time.replace(second=0, microsecond=0)

        element_id = compute_and_register_element_id(
            "time_input",
            user_key=key,
            # `required` is hashed only for unkeyed widgets: toggling it cannot
            # make a stored time illegal. `step` stays in the keyed identity
            # because it changes which fields the widget edits.
            key_as_main_identity={"step"},
            dg=self.dg,
            label=label,
            value=parsed_time if isinstance(value, (datetime, time)) else value,
            help=help,
            step=step,
            width=width,
            required=required,
        )
        del value

        if get_session_state().get_filtered_value(key) is None:
            parsed_time = None

        time_input_proto = TimeInputProto()
        time_input_proto.size = size_proto
        time_input_proto.id = element_id
        time_input_proto.label = label
        if isinstance(step, bool) or not isinstance(step, (int, timedelta)):
            raise StreamlitInvalidParameterTypeError(
                "step",
                type(step).__name__,
                ["int", "timedelta"],
            )
        if isinstance(step, timedelta):
            step = int(step.total_seconds())
        if not 1 <= step <= timedelta(hours=23).seconds:
            # Use unit labels so the message reads [1 second, 23 hours]
            # rather than [1, 82800].
            raise StreamlitValueOutOfRangeError(
                "step",
                value=f"{step} seconds",
                min_value="1 second",
                max_value="23 hours",
            )

        serde = TimeInputSerde(parsed_time, step=step)
        if parsed_time is not None:
            time_input_proto.default = parsed_time.strftime(serde._wire_fmt)
        time_input_proto.form_id = current_form_id(self.dg)
        time_input_proto.step = step
        time_input_proto.disabled = disabled
        time_input_proto.required = required
        time_input_proto.label_visibility.value = get_label_visibility_proto_value(
            label_visibility
        )

        if help is not None:
            time_input_proto.help = to_help_str(help)

        if bind == "query-params" and key is not None:
            time_input_proto.query_param_key = str(key)

        if format not in {"12h", "24h", "localized"}:
            raise StreamlitValueError("format", ["'12h'", "'24h'", "'localized'"])
        time_input_proto.format = format

        if isinstance(on_change, str) and on_change == "ignore":
            time_input_proto.ignore_rerun = True

        widget_state = register_widget(
            time_input_proto.id,
            on_change_handler=on_change_callback,
            args=args,
            kwargs=kwargs,
            deserializer=serde.deserialize,
            serializer=serde.serialize,
            validator=serde.validate,
            ctx=ctx,
            value_type="string_value",
            disabled=disabled,
            bind=bind,
            persist_state=persist_state,
            clearable=(parsed_time is None),
        )

        if widget_state.value_changed:
            if (serialized_value := serde.serialize(widget_state.value)) is not None:
                time_input_proto.value = serialized_value
            time_input_proto.set_value = True

        layout_config = create_layout_config(width=width)

        self.dg._enqueue(
            "time_input",
            time_input_proto,
            layout_config=layout_config,
            has_one_shot_effect=widget_state.value_changed,
            agent_props=agent_spec.element(
                "time_input",
                key=element_id,
                action="value",
                # No initial time, and not required: a later value can be cleared.
                clearable=parsed_time is None and not required,
                # JSON Schema "time" is RFC 3339 and requires an offset. A naive
                # time has none, so the value stays a plain string.
                value_schema=agent_spec.STRING,
                label=label,
                # Times serialize as ISO 8601, which is also what the public
                # API accepts back.
                step=step,
                format=time_input_proto.format,
                help=time_input_proto.help or None,
                disabled=disabled,
                required=required,
                label_visibility=label_visibility,
                on_change="ignore" if on_change == "ignore" else "rerun",
            ),
        )
        return widget_state.value

    @overload
    def datetime_input(
        self,
        label: str,
        value: None,
        min_value: DateTimeValue = None,
        max_value: DateTimeValue = None,
        *,  # keyword-only arguments:
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        format: str = "YYYY/MM/DD",
        step: int | timedelta = timedelta(minutes=DEFAULT_STEP_MINUTES),
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> datetime | None: ...

    @overload
    def datetime_input(
        self,
        label: str,
        value: DateTimeScalarValue = "now",
        min_value: DateTimeValue = None,
        max_value: DateTimeValue = None,
        *,  # keyword-only arguments:
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        format: str = "YYYY/MM/DD",
        step: int | timedelta = timedelta(minutes=DEFAULT_STEP_MINUTES),
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> datetime: ...

    @gather_metrics("datetime_input")
    def datetime_input(
        self,
        label: str,
        value: DateTimeValue = "now",
        min_value: DateTimeValue = None,
        max_value: DateTimeValue = None,
        *,  # keyword-only arguments:
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        format: str = "YYYY/MM/DD",
        step: int | timedelta = timedelta(minutes=DEFAULT_STEP_MINUTES),
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> datetime | None:
        r"""Display a date and time input widget.

        Parameters
        ----------
        label : str
            A short label explaining to the user what this datetime input is for.
            The label can optionally contain GitHub-flavored Markdown of the
            following types: Bold, Italics, Strikethroughs, Inline Code, Links,
            and Images. Images display like icons, with a max height equal to
            the font height.

            Unsupported Markdown elements are unwrapped so only their children
            (text contents) render. Common block-level Markdown (headings,
            lists, blockquotes) is automatically escaped and displays as
            literal text in labels.

            See the ``body`` parameter of |st.markdown|_ for additional,
            supported Markdown directives.

            For accessibility reasons, you should never set an empty label, but
            you can hide it with ``label_visibility`` if needed. In the future,
            we may disallow empty labels by raising an exception.

            .. |st.markdown| replace:: ``st.markdown``
            .. _st.markdown: https://docs.streamlit.io/develop/api-reference/text/st.markdown

        value : "now", datetime.datetime, datetime.date, datetime.time, str, or None
            The value of this widget when it first renders. This can be one of
            the following:

            - ``"now"`` (default): The widget initializes with the current date and time.
            - A ``datetime.datetime`` object: The widget initializes with the given
              datetime, stripping any timezone information.
            - A ``datetime.date`` object: The widget initializes with the given date
              at 00:00.
            - A ``datetime.time`` object: The widget initializes with today's date
              and the provided time.
            - An ISO-formatted datetime (YYYY-MM-DD hh:mm[:ss]) or date/time
              string: The widget initializes with the parsed value.
            - ``None``: The widget initializes with no value and returns ``None``
              until the user selects a datetime.

            Users can only clear the widget if you pass ``value=None``. To
            prefill a clearable widget, set its value through Session State
            using ``key``.

            Any seconds in the initial value are only preserved in the returned
            ``datetime`` when ``step`` is not a whole number of minutes
            (``step % 60 != 0``). With the default step, seconds are stripped
            from the initial value.

        min_value : "now", datetime.datetime, datetime.date, datetime.time, str, or None
            The minimum selectable datetime. This can be any of the datetime
            types accepted by ``value``.

            If this is ``None`` (default), the minimum selectable datetime is
            ten years before the initial value. If no initial value is set, the
            minimum selectable datetime is ten years before today at 00:00.

        max_value : "now", datetime.datetime, datetime.date, datetime.time, str, or None
            The maximum selectable datetime. This can be any of the datetime
            types accepted by ``value``.

            If this is ``None`` (default), the maximum selectable datetime is
            ten years after the initial value. If no initial value is set, the
            maximum selectable datetime is ten years after today at ``23:59``
            for minute-granular steps or ``23:59:59`` for sub-minute steps.

        key : str, int, or None
            An optional string or integer to use as the unique key for
            the widget. If this is ``None`` (default), a key will be
            generated for the widget based on the values of the other
            parameters. No two widgets may have the same key. Assigning
            a key stabilizes the widget's identity and preserves its
            state across reruns even when other parameters change.

            .. note::
               Changing ``format`` or ``step`` resets the widget even
               when a key is provided.

            A key lets you read or update the widget's value via
            ``st.session_state[key]``. For more details, see `Widget
            behavior <https://docs.streamlit.io/develop/concepts/architecture/widget-behavior>`_.

            Additionally, if ``key`` is provided, it will be used as a
            CSS class name prefixed with ``st-key-``.

        help : str or None
            A tooltip that gets displayed next to the widget label. Streamlit
            only displays the tooltip when ``label_visibility="visible"``. If
            this is ``None`` (default), no tooltip is displayed.

            The tooltip can optionally contain GitHub-flavored Markdown,
            including the Markdown directives described in the ``body``
            parameter of ``st.markdown``.

        on_change : callable, "rerun", "ignore", or None
            How the datetime input should respond to value changes. This controls
            whether or not Streamlit reruns the app when the user interacts
            with the datetime input. ``on_change`` can be one of the following:

            - ``"rerun"`` (default): Streamlit will rerun the app when the
              user commits a new value (pressing Enter, closing the popover
              after selecting a date or typing a complete datetime, pasting a
              datetime, or clearing the value).

            - ``"ignore"``: Streamlit will not rerun the app when the user
              commits a new value. The datetime input still updates in the UI.
              The new value is available on the next rerun triggered by
              something else, such as another widget interaction. Ignored
              commits are held in the browser and are lost if the page is
              refreshed before that rerun, unless ``bind="query-params"``
              is set (see ``bind``). Inside ``st.form``, this has no
              effect: the form already defers all commits until submit.

            - A ``callable``: Streamlit will rerun the app and execute the
              ``callable`` as a callback function before the rest of the app.

            - ``None``: This is the same as ``on_change="rerun"``. This value
              exists for backwards compatibility and shouldn't be used.

        args : list or tuple
            An optional list or tuple of args to pass to the callback.

        kwargs : dict
            An optional dict of kwargs to pass to the callback.

        format : str
            A format string controlling how the interface displays dates.
            Supports ``"YYYY/MM/DD"`` (default), ``"DD/MM/YYYY"``, or ``"MM/DD/YYYY"``.
            You may also use a period (.) or hyphen (-) as separators. This
            doesn't affect the time format.

        step : int or timedelta
            The stepping interval in seconds. This defaults to ``900`` (15
            minutes). You can also pass a ``datetime.timedelta`` object. The
            value must be between 1 second and 23 hours.

            - If ``step`` is divisible by 60: hour and minute components
              are shown. Arrow keys snap to the nearest step boundary.
            - Otherwise (``step`` is not a whole number of minutes,
              i.e. ``step % 60 != 0``): hour, minute, and second
              components are shown. The returned ``datetime`` includes
              seconds, and so does the URL query parameter when
              ``bind="query-params"``. Arrow keys snap to the nearest
              step boundary across the full time value.

            Any valid datetime may be entered regardless of the step value.
            Step does not restrict or snap the entered value.

        disabled : bool
            An optional boolean that disables the widget if set to ``True``.
            The default is ``False``.

        required : bool
            An optional boolean that requires a non-empty value if set to
            ``True``. The default is ``False``. If this is ``True``, empty
            values (``None``) cannot be submitted.

            Outside a form, clearing the field does not rerun the app, and
            the last committed value is kept. Inside a form, submission is
            blocked until the field has a value. The widget still returns
            its default value until the user provides input.

            ``required=True`` does not change the widget's default. A
            datetime input still starts at the current date and time unless
            you pass ``value=None``. Use ``value=None`` together with
            ``required=True`` for an empty required field.

            .. note::
               This check runs in the user's browser and can be bypassed.
               If requiredness is security-relevant, you must also check the
               value on the server (in your app code) after it is submitted.

        label_visibility : "visible", "hidden", or "collapsed"
            The visibility of the label. The default is ``"visible"``. If this
            is ``"hidden"``, Streamlit displays an empty spacer instead of the
            label, which can help keep the widget aligned with other widgets.
            If this is ``"collapsed"``, Streamlit displays no label or spacer.

        width : "stretch" or int
            The width of the widget. This can be one of the following:

            - ``"stretch"`` (default): The width of the widget matches the width
              of the parent container.
            - An integer specifying the width in pixels: The widget has a fixed
              width. If the specified width is greater than the width of the
              parent container, the widget matches the container width.

        size : "small", "medium", "large", or None
            The size preset of the input control. This sets the control's
            height, padding, and icon sizes. The label and font size don't
            change. This can be one of the following:

            - ``None`` (default): The control renders at ``"large"``.
            - ``"small"``: A 1.5rem (24px) tall control for dense layouts.
            - ``"medium"``: A 2rem (32px) tall control.
            - ``"large"``: A 2.5rem (40px) tall control.

            Each size matches the height of a button with the same ``size``,
            so inputs and buttons line up in a horizontal container.

        bind : "query-params" or None
            Binding mode for syncing the widget's value with a URL query
            parameter. If this is ``None`` (default), the widget's value
            is not synced to the URL. When this is set to
            ``"query-params"``, changes to the widget update the URL, and
            the widget can be initialized or updated through a query
            parameter in the URL. This requires ``key`` to be set. The
            key is used as the query parameter name.

            When the widget's value equals its default, the query
            parameter is removed from the URL to keep it clean. A bound
            query parameter can't be set or deleted through
            ``st.query_params``; it can only be programmatically changed
            through ``st.session_state``.

            Datetimes use ISO 8601 format in the URL (``YYYY-MM-DDThh:mm``,
            or ``YYYY-MM-DDThh:mm:ss`` when ``step`` has a sub-minute
            component). Invalid query parameter values are ignored and
            removed from the URL. If ``value`` is ``None``, an empty query
            parameter (e.g., ``?my_key=``) clears the widget.

            When ``on_change="ignore"``, the URL is updated as soon as the
            value is committed (pressing Enter, closing the popover after
            selecting a date or typing a complete datetime, pasting a
            datetime, or clearing the value); typing a segment alone does
            not update it. As with widgets inside a form, the URL can show
            a value that Python hasn't received yet. Python receives the
            new value on the next rerun, so a page load or share uses the
            updated URL value.

        persist_state : "page", "session", or None
            How long to preserve the widget's value when it isn't rendered.
            If this is ``None`` (default), the value is lost when the widget
            stops being rendered or the user switches pages. If this is
            ``"page"``, the value is preserved only while the user stays on the
            page where the widget is defined (for example, while the widget is
            conditionally hidden); it is discarded on a page switch and is not
            restored if the user returns to the page. If this is ``"session"``,
            the value is preserved for the entire session, including across
            page switches, so it returns when the user navigates back. This
            requires ``key`` to be set. If ``bind="query-params"`` is also set,
            the binding takes precedence: the value is stored in the URL, so it
            persists across page switches regardless of the ``persist_state``
            scope.

        Returns
        -------
        datetime.datetime or None
            The current value of the datetime input widget (without timezone)
            or ``None`` if no value has been selected.

        Examples
        --------
        **Example 1: Basic usage**

        >>> from datetime import datetime
        >>> import streamlit as st
        >>>
        >>> event_time = st.datetime_input(
        ...     "Schedule your event",
        ...     datetime(2025, 11, 19, 16, 45),
        ... )
        >>> st.write("Event scheduled for", event_time)

        .. output::
           https://doc-datetime-input.streamlit.app/
           height: 500px

        **Example 2: Empty initial value**

        To initialize an empty datetime input, use ``None`` as the value:

        >>> import streamlit as st
        >>>
        >>> event_time = st.datetime_input("Schedule your event", value=None)
        >>> st.write("Event scheduled for", event_time)

        .. output::
           https://doc-datetime-input-empty.streamlit.app/
           height: 500px

        """
        ctx = get_script_run_ctx()
        return self._datetime_input(
            label=label,
            value=value,
            min_value=min_value,
            max_value=max_value,
            key=key,
            help=help,
            on_change=on_change,
            args=args,
            kwargs=kwargs,
            format=format,
            step=step,
            disabled=disabled,
            required=required,
            label_visibility=label_visibility,
            width=width,
            size=size,
            bind=bind,
            persist_state=persist_state,
            ctx=ctx,
        )

    def _datetime_input(
        self,
        label: str,
        value: DateTimeValue = "now",
        min_value: DateTimeValue = None,
        max_value: DateTimeValue = None,
        *,  # keyword-only arguments:
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        format: str = "YYYY/MM/DD",
        step: int | timedelta = timedelta(minutes=DEFAULT_STEP_MINUTES),
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
        ctx: ScriptRunContext | None = None,
    ) -> datetime | None:
        key = to_key(key)
        size_proto = get_button_like_size_proto(size)
        on_change_callback = validate_on_change_mode(
            on_change,
            supported_modes=("rerun", "ignore"),
        )

        check_widget_policies(
            self.dg,
            key,
            on_change_callback,
            default_value=value if value != "now" else None,
        )
        label = maybe_raise_label_warnings(label, label_visibility)

        _validate_date_format(format)

        if isinstance(step, bool) or not isinstance(step, (int, timedelta)):
            raise StreamlitInvalidParameterTypeError(
                "step",
                type(step).__name__,
                ["int", "timedelta"],
            )
        step_seconds = (
            int(step.total_seconds()) if isinstance(step, timedelta) else step
        )
        if not 1 <= step_seconds <= timedelta(hours=23).seconds:
            # Use unit labels so the message reads [1 second, 23 hours]
            # rather than [1, 82800].
            raise StreamlitValueOutOfRangeError(
                "step",
                value=f"{step_seconds} seconds",
                min_value="1 second",
                max_value="23 hours",
            )
        include_seconds = _step_includes_seconds(step_seconds)

        datetime_values = _DateTimeInputValues.from_raw_values(
            value=value,
            min_value=min_value,
            max_value=max_value,
            keep_seconds=include_seconds,
        )

        default_value = datetime_values.value
        min_value_proto = _datetime_to_proto_string(
            datetime_values.min, include_seconds=include_seconds
        )
        max_value_proto = _datetime_to_proto_string(
            datetime_values.max, include_seconds=include_seconds
        )

        if isinstance(value, (datetime, date, time)):
            value_for_id: Any = (
                None
                if default_value is None
                else _datetime_to_proto_string(
                    default_value, include_seconds=include_seconds
                )
            )
        else:
            value_for_id = value

        element_id = compute_and_register_element_id(
            "date_time_input",
            user_key=key,
            # When a key is set, format and step stay in the widget identity,
            # so a format change resets the widget and a new step invalidates
            # the current selection. `required` is hashed only for unkeyed
            # widgets: toggling it cannot make a stored value incompatible, so
            # it is omitted from keyed identity.
            key_as_main_identity={"format", "step"},
            dg=self.dg,
            label=label,
            value=value_for_id,
            min_value=min_value_proto,
            max_value=max_value_proto,
            help=help,
            format=format,
            step=step,
            width=width,
            required=required,
        )
        # Track if user explicitly set bounds (before del)
        has_explicit_bounds = min_value is not None or max_value is not None
        del value, min_value, max_value

        default_value_for_proto = default_value
        if get_session_state().get_filtered_value(key) is None:
            default_value_for_proto = None

        date_time_input_proto = DateTimeInputProto()
        date_time_input_proto.size = size_proto
        date_time_input_proto.id = element_id
        date_time_input_proto.label = label
        if default_value_for_proto is not None:
            date_time_input_proto.default[:] = [
                _datetime_to_proto_string(
                    default_value_for_proto, include_seconds=include_seconds
                )
            ]
        date_time_input_proto.min = min_value_proto
        date_time_input_proto.max = max_value_proto
        date_time_input_proto.form_id = current_form_id(self.dg)
        date_time_input_proto.step = step_seconds
        date_time_input_proto.disabled = disabled
        date_time_input_proto.required = required
        date_time_input_proto.label_visibility.value = get_label_visibility_proto_value(
            label_visibility
        )
        date_time_input_proto.format = format
        date_time_input_proto.is_range = False

        if help is not None:
            date_time_input_proto.help = to_help_str(help)

        if bind == "query-params" and key is not None:
            date_time_input_proto.query_param_key = str(key)

        if isinstance(on_change, str) and on_change == "ignore":
            date_time_input_proto.ignore_rerun = True

        serde = DateTimeInputSerde(
            value=default_value_for_proto,
            min=datetime_values.min,
            max=datetime_values.max,
            step=step_seconds,
        )
        widget_state = register_widget(
            date_time_input_proto.id,
            on_change_handler=on_change_callback,
            args=args,
            kwargs=kwargs,
            deserializer=serde.deserialize,
            serializer=serde.serialize,
            validator=serde.validate,
            ctx=ctx,
            value_type="string_array_value",
            disabled=disabled,
            bind=bind,
            persist_state=persist_state,
            clearable=(default_value is None),
        )

        # A keyed input keeps its ID when its bounds change, so its held value
        # can fall outside the new ones.
        widget_state = reset_refused_held_value(
            widget_state,
            key=key,
            bind=bind,
            serializer=serde.serialize,
            deserializer=serde.deserialize,
            validator=serde.validate,
        )

        # Validate the current value against the new min/max bounds.
        # Only validate when user explicitly provided min_value or max_value.
        current_value, value_needs_reset = _validate_datetime_value(
            widget_state.value, datetime_values, has_explicit_bounds
        )

        if value_needs_reset and key is not None:
            # Update session_state so subsequent accesses in this run
            # return the corrected value. Use reset_state_value to avoid
            # the "cannot be modified after widget instantiated" error.
            get_session_state().reset_state_value(key, current_value)

            # Clear stale URL param when an out-of-bounds URL value was reset.
            if bind == "query-params":
                with get_session_state().query_params() as qp:
                    qp.remove_param(str(key))

        if value_needs_reset or widget_state.value_changed:
            date_time_input_proto.value[:] = serde.serialize(current_value)
            date_time_input_proto.set_value = True

        layout_config = create_layout_config(width=width)

        self.dg._enqueue(
            "date_time_input",
            date_time_input_proto,
            layout_config=layout_config,
            has_one_shot_effect=value_needs_reset or widget_state.value_changed,
            agent_props=agent_spec.element(
                "datetime_input",
                key=element_id,
                action="value",
                # The browser clears when the default it receives is empty.
                # Session state None empties that default even when the author
                # set one, so the flag follows the value sent to the browser.
                # A required field cannot be emptied.
                clearable=default_value_for_proto is None and not required,
                # JSON Schema "date-time" is RFC 3339 and requires an offset. A
                # naive datetime has none, so the value stays a plain string.
                value_schema=agent_spec.STRING,
                label=label,
                # The resolved bounds, which are always present: st.date_input
                # and st.datetime_input default to a window around the value
                # when the author sets none.
                min_value=date_time_input_proto.min or None,
                max_value=date_time_input_proto.max or None,
                step=step,
                format=date_time_input_proto.format or None,
                help=date_time_input_proto.help or None,
                disabled=disabled,
                required=required,
                label_visibility=label_visibility,
                on_change="ignore" if on_change == "ignore" else "rerun",
            ),
        )
        return current_value

    @overload
    def date_input(
        self,
        label: str,
        value: date | datetime | str | Literal["today"] = "today",
        min_value: NullableScalarDateValue = None,
        max_value: NullableScalarDateValue = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        format: str = "YYYY/MM/DD",
        enabled_dates: DateFilter | None = None,
        disabled_dates: DateFilter | None = None,
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
        quick_select_options: Mapping[str, DatePresetValue]
        | Literal[False]
        | None = None,
    ) -> date: ...

    @overload
    def date_input(
        self,
        label: str,
        value: None,
        min_value: NullableScalarDateValue = None,
        max_value: NullableScalarDateValue = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        format: str = "YYYY/MM/DD",
        enabled_dates: DateFilter | None = None,
        disabled_dates: DateFilter | None = None,
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
        quick_select_options: Mapping[str, DatePresetValue]
        | Literal[False]
        | None = None,
    ) -> date | None: ...

    @overload
    def date_input(
        self,
        label: str,
        value: tuple[NullableScalarDateValue]
        | tuple[NullableScalarDateValue, NullableScalarDateValue]
        | list[NullableScalarDateValue],
        min_value: NullableScalarDateValue = None,
        max_value: NullableScalarDateValue = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        format: str = "YYYY/MM/DD",
        enabled_dates: DateFilter | None = None,
        disabled_dates: DateFilter | None = None,
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
        quick_select_options: Mapping[str, DateRangePresetValue]
        | Literal[False]
        | None = None,
    ) -> DateWidgetRangeReturn: ...

    @gather_metrics("date_input")
    def date_input(
        self,
        label: str,
        value: DateValue = "today",
        min_value: NullableScalarDateValue = None,
        max_value: NullableScalarDateValue = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        format: str = "YYYY/MM/DD",
        enabled_dates: DateFilter | None = None,
        disabled_dates: DateFilter | None = None,
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
        quick_select_options: Mapping[str, QuickSelectPresetValue]
        | Literal[False]
        | None = None,
    ) -> DateWidgetReturn:
        r"""Display a date input widget.

        The date input widget can be configured to accept a single date or a
        date range. The first day of the week is determined from the user's
        locale in their browser.

        Parameters
        ----------
        label : str
            A short label explaining to the user what this date input is for.
            The label can optionally contain GitHub-flavored Markdown of the
            following types: Bold, Italics, Strikethroughs, Inline Code, Links,
            and Images. Images display like icons, with a max height equal to
            the font height.

            Unsupported Markdown elements are unwrapped so only their children
            (text contents) render. Common block-level Markdown (headings,
            lists, blockquotes) is automatically escaped and displays as
            literal text in labels.

            See the ``body`` parameter of |st.markdown|_ for additional,
            supported Markdown directives.

            For accessibility reasons, you should never set an empty label, but
            you can hide it with ``label_visibility`` if needed. In the future,
            we may disallow empty labels by raising an exception.

            .. |st.markdown| replace:: ``st.markdown``
            .. _st.markdown: https://docs.streamlit.io/develop/api-reference/text/st.markdown

        value : "today", datetime.date, datetime.datetime, str, list/tuple of these, or None
            The value of this widget when it first renders. This can be one of
            the following:

            - ``"today"`` (default): The widget initializes with the current
              date. With ``enabled_dates`` or ``disabled_dates``, if today is
              unavailable the widget snaps to the next selectable date, then
              the previous one, or becomes empty if none exist. The return
              type is still ``date``; pass ``value=None`` when that empty
              result should be typed as ``date | None``.
            - A ``datetime.date`` or ``datetime.datetime`` object: The widget
              initializes with the given date, ignoring any time if included.
              An unavailable explicit date raises; pass ``"today"`` to snap
              instead.
            - An ISO-formatted date (YYYY-MM-DD) or datetime
              (YYYY-MM-DD hh:mm:ss) string: The widget initializes with the
              given date, ignoring any time if included. Unavailable explicit
              dates raise as above.
            - A list or tuple with up to two of the above: The widget will
              initialize with the given date interval and return a tuple of the
              selected interval. You can pass an empty list to initialize the
              widget with an empty interval or a list with one value to
              initialize only the beginning date of the iterval.
            - ``None``: The widget initializes with no date and returns
              ``None`` until the user selects a date.

            For a single date, users can only clear the widget if you pass
            ``value=None``. An interval can be cleared by deleting both dates,
            but it only shows a clear button if you pass ``[]``. To prefill a
            clearable widget, set its value through Session State using
            ``key``.

        min_value : "today", datetime.date, datetime.datetime, str, or None
            The minimum selectable date. This can be any of the date types
            accepted by ``value``, except list or tuple.

            If this is ``None`` (default), the minimum selectable date is ten
            years before the initial value. If the initial value is an
            interval, the minimum selectable date is ten years before the start
            date of the interval. If no initial value is set, the minimum
            selectable date is ten years before today.

        max_value : "today", datetime.date, datetime.datetime, str, or None
            The maximum selectable date. This can be any of the date types
            accepted by ``value``, except list or tuple.

            If this is ``None`` (default), the maximum selectable date is ten
            years after the initial value. If the initial value is an interval,
            the maximum selectable date is ten years after the end date of the
            interval. If no initial value is set, the maximum selectable date
            is ten years after today.

        key : str, int, or None
            An optional string or integer to use as the unique key for
            the widget. If this is ``None`` (default), a key will be
            generated for the widget based on the values of the other
            parameters. No two widgets may have the same key. Assigning
            a key stabilizes the widget's identity and preserves its
            state across reruns even when other parameters change.

            .. note::
               Changing ``format`` resets the widget even when a key is
               provided.

            A key lets you read or update the widget's value via
            ``st.session_state[key]``. For more details, see `Widget
            behavior <https://docs.streamlit.io/develop/concepts/architecture/widget-behavior>`_.

            Additionally, if ``key`` is provided, it will be used as a
            CSS class name prefixed with ``st-key-``.

        help : str or None
            A tooltip that gets displayed next to the widget label. Streamlit
            only displays the tooltip when ``label_visibility="visible"``. If
            this is ``None`` (default), no tooltip is displayed.

            The tooltip can optionally contain GitHub-flavored Markdown,
            including the Markdown directives described in the ``body``
            parameter of ``st.markdown``.

        on_change : callable, "rerun", "ignore", or None
            How the date input should respond to value changes. This controls
            whether or not Streamlit reruns the app when the user interacts
            with the date input. ``on_change`` can be one of the following:

            - ``"rerun"`` (default): Streamlit will rerun the app when the
              user commits a new value (selecting a date in the calendar,
              closing the popover after typing a complete date, pasting a
              date, or clearing the value).

            - ``"ignore"``: Streamlit will not rerun the app when the user
              commits a new value. The date input still updates in the UI.
              The new value is available on the next rerun triggered by
              something else, such as another widget interaction. Ignored
              commits are held in the browser and are lost if the page is
              refreshed before that rerun, unless ``bind="query-params"``
              is set (see ``bind``). Inside ``st.form``, this has no
              effect: the form already defers all commits until submit.

            - A ``callable``: Streamlit will rerun the app and execute the
              ``callable`` as a callback function before the rest of the app.

            - ``None``: This is the same as ``on_change="rerun"``. This value
              exists for backwards compatibility and shouldn't be used.

        args : list or tuple
            An optional list or tuple of args to pass to the callback.

        kwargs : dict
            An optional dict of kwargs to pass to the callback.

        format : str
            A format string controlling how the interface should display dates.
            Supports ``"YYYY/MM/DD"`` (default), ``"DD/MM/YYYY"``, or ``"MM/DD/YYYY"``.
            You may also use a period (.) or hyphen (-) as separators.

        enabled_dates : date, datetime, str, list-like of these, or None
            Dates and weekdays that are selectable between ``min_value`` and
            ``max_value``. If this is ``None`` (default), every date in that
            window is selectable. Accepts exact dates (``date``, ``datetime``,
            ISO strings, or ``"today"``), English weekday names
            (``"monday"`` through ``"sunday"``), or a list-like of these (list,
            tuple, set, Series, Index, NumPy array). Cannot be set together
            with ``disabled_dates``. When this is set, every other date is
            unavailable. An empty collection makes every date unavailable;
            pass ``value=None`` (or ``value=()`` for a range) in that case.

            For a range ``value``, only the start and end dates must be
            selectable (or just the start of a partial range); the range may
            span unavailable days. In the range calendar, quick-select options
            such as "Past Week" shrink to the nearest selectable start and end
            within ``min_value`` and ``max_value``. Options with no selectable
            range are hidden.

            A weekday name always means the same day of the week, whatever the
            user's locale or first day of the week. If a keyed widget's current
            value becomes unavailable, Streamlit resets it to the widget's
            default.

        disabled_dates : date, datetime, str, list-like of these, or None
            Dates and weekdays that are not selectable between ``min_value``
            and ``max_value``. If this is ``None`` (default), no dates are
            disabled. Accepts the same forms as ``enabled_dates``. Cannot be
            set together with ``enabled_dates``. An empty collection disables
            nothing. Range endpoints, weekday names, quick-select snapping,
            and keyed resets follow the same rules as ``enabled_dates``.

        disabled : bool
            An optional boolean that disables the date input if set to
            ``True``. The default is ``False``.

        required : bool
            An optional boolean that requires a non-empty value if set to
            ``True``. The default is ``False``. If this is ``True``, empty
            values cannot be submitted.

            Outside a form, clearing the field does not rerun the app, and
            the last committed value is kept. Inside a form, submission is
            blocked until the field has a value. The widget still returns
            its default value until the user provides input.

            ``required=True`` does not change the widget's default. A date
            input still starts at today unless you pass ``value=None``. Use
            ``value=None`` together with ``required=True`` for an empty
            required field. In range mode, a complete start and end date is
            non-empty; ``()``, a missing bound, and a one-element interval
            are empty. Use ``value=[]`` together with ``required=True`` for
            an empty required range.

            .. note::
               This check runs in the user's browser and can be bypassed.
               If requiredness is security-relevant, you must also check the
               value on the server (in your app code) after it is submitted.

        label_visibility : "visible", "hidden", or "collapsed"
            The visibility of the label. The default is ``"visible"``. If this
            is ``"hidden"``, Streamlit displays an empty spacer instead of the
            label, which can help keep the widget aligned with other widgets.
            If this is ``"collapsed"``, Streamlit displays no label or spacer.

        width : "stretch" or int
            The width of the date input widget. This can be one of the following:

            - ``"stretch"`` (default): The width of the widget matches the
              width of the parent container.
            - An integer specifying the width in pixels: The widget has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the widget matches the width
              of the parent container.

        size : "small", "medium", "large", or None
            The size preset of the input control. This sets the control's
            height, padding, and icon sizes, and the height of any dropdown
            menu items. The label and font size don't change. This can be one
            of the following:

            - ``None`` (default): The control renders at ``"large"``.
            - ``"small"``: A 1.5rem (24px) tall control for dense layouts.
            - ``"medium"``: A 2rem (32px) tall control.
            - ``"large"``: A 2.5rem (40px) tall control.

            Each size matches the height of a button with the same ``size``,
            so inputs and buttons line up in a horizontal container.

        bind : "query-params" or None
            Binding mode for syncing the widget's value with a URL query
            parameter. If this is ``None`` (default), the widget's value
            is not synced to the URL. When this is set to
            ``"query-params"``, changes to the widget update the URL, and
            the widget can be initialized or updated through a query
            parameter in the URL. This requires ``key`` to be set. The
            key is used as the query parameter name.

            When the widget's value equals its default, the query
            parameter is removed from the URL to keep it clean. A bound
            query parameter can't be set or deleted through
            ``st.query_params``; it can only be programmatically changed
            through ``st.session_state``.

            Dates use ISO 8601 format (YYYY-MM-DD) in the URL. Invalid
            query parameter values are ignored and removed from the URL.
            If ``value`` is ``None``, an empty query parameter (e.g.,
            ``?vacation=``) clears the widget. Date ranges use repeated
            parameters (e.g.,
            ``?vacation=2025-01-01&vacation=2025-01-31``).

            When ``on_change="ignore"``, the URL is updated as soon as the
            value is committed (selecting a date in the calendar, closing
            the popover after typing a complete date, pasting a date, or
            clearing the value); typing in the field alone does not update
            it. As with widgets inside a form, the URL can show a value
            that Python hasn't received yet. Python receives the new value
            on the next rerun, so a page load or share uses the updated
            URL value.

        persist_state : "page", "session", or None
            How long to preserve the widget's value when it isn't rendered.
            If this is ``None`` (default), the value is lost when the widget
            stops being rendered or the user switches pages. If this is
            ``"page"``, the value is preserved only while the user stays on the
            page where the widget is defined (for example, while the widget is
            conditionally hidden); it is discarded on a page switch and is not
            restored if the user returns to the page. If this is ``"session"``,
            the value is preserved for the entire session, including across
            page switches, so it returns when the user navigates back. This
            requires ``key`` to be set. If ``bind="query-params"`` is also set,
            the binding takes precedence: the value is stored in the URL, so it
            persists across page switches regardless of the ``persist_state``
            scope.

        quick_select_options : dict, False, or None
            Presets for the quick-select control below the calendar. If this
            is ``None`` (default), range inputs show Streamlit's built-in
            presets when ``min_value`` is more than two years in the past
            (true for the default ``min_value``), and single-date inputs show
            no quick-select control.

            If this is ``False`` or an empty dictionary, Streamlit hides the
            control.

            If this is a non-empty dictionary, the control always appears and
            shows only your presets, in dictionary order. Each key is a label
            (a non-empty string, displayed as plain text). For a single-date
            input, each value is one date (``date``, ``datetime``, ISO string,
            or ``"today"``). For a date range input, each value is a
            ``(start, end)`` pair of those. Whether the widget is a single-date or
            date range input depends on ``value``, so the preset shape must
            match it.

            Streamlit uses presets exactly as you give them. A preset whose
            dates are outside ``min_value`` and ``max_value``, are unavailable
            under ``enabled_dates`` or ``disabled_dates``, or form a range that
            ends before it starts appears disabled and cannot be selected. It
            is not an error, so presets computed from today's date work on
            every day. The calendar stays open after a preset is chosen, and
            choosing the active preset again clears a widget that allows an
            empty value. Pass a ``key`` when presets are computed from today's
            date. Without a key, changing the presets resets the widget.

        Returns
        -------
        datetime.date or a tuple with 0-2 dates or None
            The current value of the date input widget or ``None`` if no date has been
            selected.

        Examples
        --------
        **Example 1: Basic usage**

        >>> from datetime import date
        >>> import streamlit as st
        >>>
        >>> d = st.date_input("When's your birthday", date(2019, 7, 6))
        >>> st.write("Your birthday is:", d)

        .. output::
           https://doc-date-input.streamlit.app/
           height: 380px

        **Example 2: Date range**

        >>> from datetime import date, datetime
        >>> import streamlit as st
        >>>
        >>> today = datetime.now()
        >>> next_year = today.year + 1
        >>> jan_1 = date(next_year, 1, 1)
        >>> dec_31 = date(next_year, 12, 31)
        >>>
        >>> d = st.date_input(
        ...     "Select your vacation for next year",
        ...     (jan_1, date(next_year, 1, 7)),
        ...     jan_1,
        ...     dec_31,
        ...     format="MM.DD.YYYY",
        ... )
        >>> d

        .. output::
           https://doc-date-input1.streamlit.app/
           height: 380px

        **Example 3: Empty initial value**

        To initialize an empty date input, use ``None`` as the value:

        >>> import streamlit as st
        >>>
        >>> d = st.date_input("When's your birthday", value=None)
        >>> st.write("Your birthday is:", d)

        .. output::
           https://doc-date-input-empty.streamlit.app/
           height: 380px

        **Example 4: Allow only specific dates**

        >>> from datetime import date
        >>> import streamlit as st
        >>>
        >>> d = st.date_input(
        ...     "Appointment",
        ...     value=date(2026, 8, 25),
        ...     enabled_dates=[date(2026, 8, 25), date(2026, 8, 26), "monday"],
        ... )
        >>> st.write("Selected:", d)

        **Example 5: Disable weekends and holidays**

        >>> from datetime import date
        >>> import streamlit as st
        >>>
        >>> d = st.date_input(
        ...     "Trading day",
        ...     disabled_dates=["saturday", "sunday", date(2026, 12, 25)],
        ... )
        >>> st.write("Selected:", d)

        **Example 6: Reporting range that may span unavailable days**

        >>> from datetime import date
        >>> import streamlit as st
        >>>
        >>> period = st.date_input(
        ...     "Reporting period",
        ...     value=(date(2026, 8, 24), date(2026, 8, 28)),
        ...     disabled_dates=["saturday", "sunday", date(2026, 9, 7)],
        ... )
        >>> st.write("Selected:", period)

        **Example 7: Custom quick-select presets**

        >>> from datetime import date, timedelta
        >>> import streamlit as st
        >>>
        >>> yesterday = date.today() - timedelta(days=1)
        >>>
        >>> period = st.date_input(
        ...     "Reporting period",
        ...     value=(yesterday - timedelta(days=29), yesterday),
        ...     max_value=yesterday,
        ...     key="reporting_period",
        ...     quick_select_options={
        ...         "Previous day": (yesterday, yesterday),
        ...         "Last 7 complete days": (yesterday - timedelta(days=6), yesterday),
        ...         "Last 30 complete days": (
        ...             yesterday - timedelta(days=29),
        ...             yesterday,
        ...         ),
        ...     },
        ... )
        >>> st.write("Selected:", period)

        """
        ctx = get_script_run_ctx()
        return self._date_input(
            label=label,
            value=value,
            min_value=min_value,
            max_value=max_value,
            key=key,
            help=help,
            on_change=on_change,
            args=args,
            kwargs=kwargs,
            format=format,
            enabled_dates=enabled_dates,
            disabled_dates=disabled_dates,
            disabled=disabled,
            required=required,
            label_visibility=label_visibility,
            width=width,
            size=size,
            bind=bind,
            persist_state=persist_state,
            quick_select_options=quick_select_options,
            ctx=ctx,
        )

    def _date_input(
        self,
        label: str,
        value: DateValue = "today",
        min_value: NullableScalarDateValue = None,
        max_value: NullableScalarDateValue = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        format: str = "YYYY/MM/DD",
        enabled_dates: DateFilter | None = None,
        disabled_dates: DateFilter | None = None,
        disabled: bool = False,
        required: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
        quick_select_options: Mapping[str, QuickSelectPresetValue]
        | Literal[False]
        | None = None,
        ctx: ScriptRunContext | None = None,
    ) -> DateWidgetReturn:
        key = to_key(key)
        size_proto = get_button_like_size_proto(size)
        on_change_callback = validate_on_change_mode(
            on_change,
            supported_modes=("rerun", "ignore"),
        )

        check_widget_policies(
            self.dg,
            key,
            on_change_callback,
            # An empty interval is the range-mode counterpart of `value=None`,
            # so prefilling it through Session State is not a duplicate default.
            default_value=None if value == "today" or value in ([], ()) else value,
        )
        label = maybe_raise_label_warnings(label, label_visibility)

        def parse_date_deterministic_for_id(v: NullableScalarDateValue) -> str | None:
            if v == "today":
                # For ID purposes, no need to parse the input string.
                return None
            if isinstance(v, str):
                # For ID purposes, no need to parse the input string.
                return v
            if isinstance(v, datetime):
                return _date_to_proto_string(v.date())
            if isinstance(v, date):
                return _date_to_proto_string(v)

            return None

        parsed_min_date = parse_date_deterministic_for_id(min_value)
        parsed_max_date = parse_date_deterministic_for_id(max_value)

        parsed: str | list[str | None] | None
        if value == "today":
            parsed = None
        elif isinstance(value, Sequence):
            parsed = [parse_date_deterministic_for_id(v) for v in value]  # ty: ignore[invalid-argument-type]
        else:
            parsed = parse_date_deterministic_for_id(value)

        availability = _parse_date_availability(enabled_dates, disabled_dates)
        # Hash the normalized filter, with "today" kept symbolic, under its
        # public parameter name. Always pass both kwargs (as None when unused)
        # so ID computation stays aligned with the public signature.
        availability_payload = (
            None
            if availability is None
            else {
                "dates": availability.id_exact_entries,
                "weekdays": availability.id_weekdays,
            }
        )
        enabled_dates_id = (
            availability_payload
            if availability is not None and availability.param_name == "enabled_dates"
            else None
        )
        disabled_dates_id = (
            availability_payload
            if availability is not None and availability.param_name == "disabled_dates"
            else None
        )

        element_id = compute_and_register_element_id(
            "date_input",
            user_key=key,
            # When a key is set, only format stays in the widget identity, so a
            # format change resets the widget. min_value and max_value can
            # change without remounting. Availability follows the same rule.
            # `required` is hashed only for unkeyed widgets: toggling it cannot
            # make a stored value incompatible, so it is omitted from keyed
            # identity.
            key_as_main_identity={"format"},
            dg=self.dg,
            label=label,
            value=parsed,
            min_value=parsed_min_date,
            max_value=parsed_max_date,
            help=help,
            format=format,
            width=width,
            required=required,
            enabled_dates=enabled_dates_id,
            disabled_dates=disabled_dates_id,
            # Changing the presets resets an unkeyed widget. With a key, only
            # ``format`` stays in the identity, so a keyed widget keeps its
            # value.
            quick_select_options=_quick_select_options_for_id(quick_select_options),
        )
        _validate_date_format(format)

        # Presets are validated against the mode that `value` implies, like
        # `value` itself. Session State can still turn a keyed widget into the
        # other mode; that case is handled below once the mode is resolved.
        value_implies_range = _is_date_sequence(value)
        quick_select_mode, quick_select_entries = _parse_quick_select_options(
            quick_select_options, is_range=value_implies_range
        )

        value_was_today = value == "today"
        parsed_values = _DateInputValues.from_raw_values(
            value=value,
            min_value=min_value,
            max_value=max_value,
        )

        # Track if user explicitly set bounds (before del)
        has_explicit_bounds = min_value is not None or max_value is not None

        if value == "today":
            # The stored value determines whether the widget accepts a range.
            # The widget ID is already fixed.
            state_value = get_session_state().get_filtered_value(key)
            if state_value is not MISSING_SESSION_STATE_VALUE:
                # Read only the stored value's single/range shape here. Parsing
                # it as the default can raise when the bounds changed since it
                # was stored, so the branches below either keep the "today"
                # default or catch that error.
                _, stored_is_range = _parse_date_value(value=state_value)
                if availability is not None:
                    # Keep the snapped today value as the reset target. A
                    # stored date that is still selectable is returned from
                    # widget state. Carry range mode so an out-of-bounds or
                    # unavailable stored range does not collapse to a
                    # single-date control. For implicit bounds, also keep the
                    # stored-value window so a historical Session State date
                    # or range stays selectable near itself (otherwise
                    # bounds_filtered can drop allowlisted endpoints).
                    if stored_is_range:
                        parsed_values = replace(parsed_values, is_range=True)
                    if not has_explicit_bounds:
                        try:
                            stored_values = _DateInputValues.from_raw_values(
                                value=state_value,
                                min_value=min_value,
                                max_value=max_value,
                            )
                        except (  # pragma: no cover - implicit bounds are 10 years around the stored value
                            StreamlitValueBelowMinError,
                            StreamlitValueAboveMaxError,
                        ):
                            pass
                        else:
                            # Empty disabled_dates disables nothing — same
                            # Session State / bounds path as omitting the filter.
                            if (
                                availability.mode
                                == DateInputProto.AvailabilityMode.BLOCK
                                and not availability.exact_dates
                                and not availability.weekdays
                            ):
                                parsed_values = stored_values
                                value_was_today = False
                            else:
                                # Widen so today remains a valid reset target
                                # while historical nearby dates stay in range.
                                parsed_values = replace(
                                    parsed_values,
                                    min=min(parsed_values.min, stored_values.min),
                                    max=max(parsed_values.max, stored_values.max),
                                )
                else:
                    try:
                        stored_values = _DateInputValues.from_raw_values(
                            value=state_value,
                            min_value=min_value,
                            max_value=max_value,
                        )
                    except (
                        StreamlitValueBelowMinError,
                        StreamlitValueAboveMaxError,
                    ):
                        # Changed bounds invalidated the stored date; keep the
                        # "today" default as the reset target, but preserve
                        # range mode so the widget does not collapse to a
                        # single-date control.
                        if stored_is_range:
                            parsed_values = replace(parsed_values, is_range=True)
                        value_was_today = False
                    else:
                        parsed_values = stored_values
                        # The stored value replaces the "today" default, so it
                        # must not snap.
                        value_was_today = False

        parsed_values = _apply_availability_to_parsed_values(
            parsed_values,
            availability,
            value_was_today=value_was_today,
        )

        if (
            quick_select_mode == DateInputProto.QuickSelectMode.CUSTOM
            and parsed_values.is_range != value_implies_range
        ):
            # Session State switched the widget into the other mode, so the
            # presets no longer fit. Hide them for this run instead of raising.
            quick_select_mode = DateInputProto.QuickSelectMode.HIDDEN
            quick_select_entries = []

        del value, min_value, max_value, enabled_dates, disabled_dates

        date_input_proto = DateInputProto()
        date_input_proto.size = size_proto
        date_input_proto.id = element_id
        date_input_proto.is_range = parsed_values.is_range
        date_input_proto.disabled = disabled
        date_input_proto.required = required
        date_input_proto.label_visibility.value = get_label_visibility_proto_value(
            label_visibility
        )
        date_input_proto.format = format
        date_input_proto.label = label
        if parsed_values.value is None:
            # An empty array represents the empty state. The reason for using an empty
            # array here is that we cannot optional keyword for repeated fields
            # in protobuf.
            date_input_proto.default[:] = []
        else:
            date_input_proto.default[:] = [
                _date_to_proto_string(v) for v in parsed_values.value
            ]
        date_input_proto.min = _date_to_proto_string(parsed_values.min)
        date_input_proto.max = _date_to_proto_string(parsed_values.max)
        date_input_proto.form_id = current_form_id(self.dg)

        proto_availability = (
            None
            if availability is None
            else availability.bounds_filtered(parsed_values.min, parsed_values.max)
        )
        if proto_availability is not None:
            date_input_proto.availability_mode = proto_availability.mode
            date_input_proto.filter_dates[:] = [
                _date_to_proto_string(d) for d in sorted(proto_availability.exact_dates)
            ]
            date_input_proto.filter_weekdays[:] = sorted(proto_availability.weekdays)

        date_input_proto.quick_select_mode = quick_select_mode
        for preset_label, preset_dates in quick_select_entries:
            preset_proto = date_input_proto.quick_select_options.add()
            preset_proto.label = preset_label
            preset_proto.dates[:] = [_date_to_proto_string(d) for d in preset_dates]

        if help is not None:
            date_input_proto.help = to_help_str(help)

        if bind == "query-params" and key is not None:
            date_input_proto.query_param_key = str(key)

        if isinstance(on_change, str) and on_change == "ignore":
            date_input_proto.ignore_rerun = True

        serde = DateInputSerde(parsed_values, availability=proto_availability)

        widget_state = register_widget(
            date_input_proto.id,
            on_change_handler=on_change_callback,
            args=args,
            kwargs=kwargs,
            deserializer=serde.deserialize,
            serializer=serde.serialize,
            validator=serde.validate,
            ctx=ctx,
            value_type="string_array_value",
            disabled=disabled,
            bind=bind,
            persist_state=persist_state,
            clearable=(parsed_values.value is None),
        )

        # A keyed input keeps its ID when `value` switches between one date and
        # a range or its bounds or available dates change, so its held value
        # can be in the wrong mode or no longer selectable.
        widget_state = reset_refused_held_value(
            widget_state,
            key=key,
            bind=bind,
            serializer=serde.serialize,
            deserializer=serde.deserialize,
            validator=serde.validate,
        )

        # Validate the current value against the new min/max bounds.
        # Only validate when user explicitly provided min_value or max_value.
        current_value, value_needs_reset = _validate_date_value(
            widget_state.value, parsed_values, has_explicit_bounds
        )
        # Availability reset runs even without explicit bounds.
        if not value_needs_reset:
            current_value, value_needs_reset = _validate_date_availability(
                current_value, parsed_values, proto_availability
            )

        # Reset if needed.
        if value_needs_reset and key is not None:
            # Update session_state so subsequent accesses in this run
            # return the corrected value. Use reset_state_value to avoid
            # the "cannot be modified after widget instantiated" error.
            get_session_state().reset_state_value(key, current_value)

            # Clear stale URL param when an out-of-bounds URL value was reset.
            if bind == "query-params":
                with get_session_state().query_params() as qp:
                    qp.remove_param(str(key))

        # Defensive check: re-sync the browser whenever what it sent differs from
        # the serialized resolved value (same pattern as button_group label
        # changes).
        correct_serialization = serde.serialize(current_value)
        frontend_out_of_sync = (
            widget_state.incoming_serialized_values is not None
            and widget_state.incoming_serialized_values != correct_serialization
        )
        if value_needs_reset or widget_state.value_changed or frontend_out_of_sync:
            date_input_proto.value[:] = correct_serialization
            date_input_proto.set_value = True

        layout_config = create_layout_config(width=width)

        # Keep these as explicit kwargs so ty can check agent_spec.element.
        agent_report = (
            proto_availability.agent_report()
            if agent_spec.is_recording() and proto_availability is not None
            else None
        )
        agent_enabled = (
            agent_report
            if proto_availability is not None
            and proto_availability.param_name == "enabled_dates"
            else None
        )
        agent_disabled = (
            agent_report
            if proto_availability is not None
            and proto_availability.param_name == "disabled_dates"
            else None
        )

        self.dg._enqueue(
            "date_input",
            date_input_proto,
            layout_config=layout_config,
            has_one_shot_effect=value_needs_reset
            or widget_state.value_changed
            or frontend_out_of_sync,
            agent_props=agent_spec.element(
                "date_input",
                key=element_id,
                action="value",
                # No initial date, and not required: a later value can be cleared.
                clearable=parsed_values.value is None and not required,
                value_schema=agent_spec.range_of(agent_spec.DATE, partial=True)
                if parsed_values.is_range
                else agent_spec.DATE,
                label=label,
                min_value=date_input_proto.min or None,
                max_value=date_input_proto.max or None,
                format=date_input_proto.format or None,
                help=date_input_proto.help or None,
                disabled=disabled,
                required=required,
                enabled_dates=agent_enabled,
                disabled_dates=agent_disabled,
                label_visibility=label_visibility,
                on_change="ignore" if on_change == "ignore" else "rerun",
            ),
        )
        return current_value

    @property
    def dg(self) -> DeltaGenerator:
        """The associated DeltaGenerator."""
        return cast("DeltaGenerator", self)
