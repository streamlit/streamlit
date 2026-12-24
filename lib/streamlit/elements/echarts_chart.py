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

import json
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from numbers import Integral, Real
from operator import itemgetter
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Literal,
    Protocol,
    TypeAlias,
    TypedDict,
    TypeGuard,
    cast,
    get_args,
    overload,
)

from streamlit import dataframe_util
from streamlit.elements.lib import agent_data, agent_spec, column_types
from streamlit.elements.lib.form_utils import current_form_id
from streamlit.elements.lib.layout_utils import (
    Height,
    LayoutConfig,
    Width,
    is_int,
    validate_height,
    validate_width,
)
from streamlit.elements.lib.policies import check_widget_policies
from streamlit.elements.lib.utils import (
    Key,
    compute_and_register_element_id,
    normalize_alt,
    to_key,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitDataframeConversionError,
    StreamlitIncompatibleParametersError,
    StreamlitInvalidParameterTypeError,
    StreamlitValueError,
)
from streamlit.logger import get_logger
from streamlit.proto.EChartsChart_pb2 import EChartsChart as EChartsChartProto
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx
from streamlit.runtime.state import (
    WidgetCallback,
    get_session_state,
    register_widget,
    validate_on_change_mode,
)
from streamlit.util import ReadOnlyAttributeDictionary, calc_hash

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator


_LOGGER: Final = get_logger(__name__)

# ECharts option objects have no intrinsic dimensions, so "content" width/height
# resolve to these fixed defaults (unless a pyecharts chart exposes its own).
# The height mirrors the frontend's ``theme.sizes.defaultChartHeight`` token, so
# an ECharts chart lines up with the Vega-based charts (``st.line_chart`` and
# friends) that render at exactly that height. There is no matching width: the
# ``defaultChartWidth`` token is a Vega *view* dimension and does not correspond
# to any rendered content width, so this is a plain fallback.
#
# ``defaultChartHeight`` is ``21.875rem``, so it scales with
# ``theme.baseFontSize``. The ``height="content"`` fallback is a fixed 350px,
# while a ``height="stretch"`` chart in a parent without a definite height uses
# the rem-based token as its minimum height. Under a non-default base font
# size, the two heights differ.
_DEFAULT_CONTENT_WIDTH: Final = 700
_DEFAULT_CONTENT_HEIGHT: Final = 350

# pyecharts always populates ``InitOpts`` with these values, even when the author
# never chose a size. Honoring them would make a pyecharts chart render at a
# different size than an equivalent dict spec, so they are treated as "unset".
_PYECHARTS_DEFAULT_WIDTH: Final = "900px"
_PYECHARTS_DEFAULT_HEIGHT: Final = "500px"

# Series types provided by the separate ECharts GL extension, which is not
# bundled. ECharts renders an empty chart for these and only logs to the browser
# console, so they are rejected in Python where the cause can be explained.
_GL_SERIES_TYPES: Final = frozenset(
    {
        "bar3D",
        "flowGL",
        "globe",
        "graphGL",
        "line3D",
        "lines3D",
        "linesGL",
        "map3D",
        "polygons3D",
        "scatter3D",
        "scatterGL",
        "surface",
    }
)

# Components from the same ECharts GL extension. Unlike the series types above
# these are top-level option keys, so they are matched per option variant.
_GL_COMPONENT_KEYS: Final = frozenset(
    {"geo3D", "globe", "grid3D", "mapbox3D", "maptalks3D"}
)

# Series types from other ECharts extensions that Streamlit doesn't bundle,
# mapped to the package that provides them. This list is best-effort: any other
# third-party series also renders as an empty chart rather than raising.
_EXTENSION_SERIES_TYPES: Final = {
    "liquidFill": "echarts-liquidfill",
    "wordCloud": "echarts-wordcloud",
}

# Bare ``function (...)`` in a JSON string (pyecharts ``dump_options``). A
# substring match on ``"function"`` is too broad — it would treat a parse
# failure whose payload merely contains the word "function" as a callback.
_BARE_JS_FUNCTION: Final = re.compile(r"\bfunction\s*\(")

# pyecharts ``JsCode`` wraps JavaScript as ``--x_x--<code>--x_x--``.
# ``dump_options_with_quotes`` emits that encoding as a JSON string value.
_PYECHARTS_JSCODE_SENTINEL: Final = "--x_x--"

# The named formats a tooltip ``valueFormatter`` or label ``formatter`` string
# accepts (the same set as ``st.metric``). Mirrors ``NAMED_NUMBER_FORMATS`` in the
# frontend's ``util/formatNumber.ts``.
_NAMED_NUMBER_FORMATS: Final = frozenset(get_args(column_types.NumberFormat))

# The ``data_type`` values of a selection, in the order the browser reports them.
_SELECTION_DATA_TYPES: Final = ("main", "node", "edge")

# The axis components whose ``axisLabel`` and ``axisPointer.label`` formatters
# accept number formats. Mirrors ``NUMBER_FORMAT_AXIS_KEYS`` in the frontend's
# ``EChartsChart/tooltipFormatters.ts``.
_NUMBER_FORMAT_AXIS_KEYS: Final = (
    "xAxis",
    "yAxis",
    "radiusAxis",
    "angleAxis",
    "singleAxis",
    "parallelAxis",
)

# One token of a printf-style format string: literal text, an escaped ``%%``, or
# a placeholder. The alternatives and their order mirror the parser of the
# frontend's vendored sprintf (``frontend/lib/src/vendor/sprintf.js``), so a
# string this rejects would also fail there.
_PRINTF_TOKEN: Final = re.compile(
    r"[^%]+|%%|(?P<placeholder>%(?:[1-9][0-9]*\$|\([^)]+\))?\+?(?:0|'[^$])?-?"
    r"[,_]?[0-9]*(?:\.[0-9]+)?[b-gijostTuvxX])"
)


class EChartsCompatible(Protocol):
    """Duck-typed protocol for objects convertible to an ECharts option.

    ``pyecharts`` charts implement ``dump_options`` to emit a JSON string, so
    they satisfy this protocol without ``pyecharts`` being a Streamlit
    dependency.
    """

    def dump_options(self) -> str: ...


# Input accepted by ``st.echarts_chart``: an option ``Mapping``, a JSON string,
# or a duck-typed ``pyecharts`` chart.
EChartsSpec: TypeAlias = Mapping[str, Any] | str | EChartsCompatible


class EChartsSelectionState(ReadOnlyAttributeDictionary):
    """
    The schema for the ECharts chart selection state.

    The selection state is stored in a read-only dictionary-like object that
    supports both key and attribute notation. To set or clear a selection from
    Python, assign a dictionary with the same schema to the chart's key in
    Session State.

    This is a Streamlit-normalized snapshot of ECharts selection events, not
    the raw ``selectchanged`` or ``brushSelected`` payload. Exposed field
    names use ``snake_case``; ECharts string values, such as
    ``brush_type="lineX"``, remain unchanged.

    Empty series groups that ECharts emits are omitted, so ``selected[0]`` is
    the first series that has a selection, not necessarily series 0. Iterate
    the groups and match ``series_index``. A brush region can appear in
    ``areas`` even when it hits no data (``selected`` is empty).

    Attributes
    ----------
    selected : list[dict[str, Any]]
        The union of native and brushed selections, grouped by ECharts series
        and data type. Each entry contains ``series_index``, ``series_id``,
        ``series_name``, ``data_type``, and ``data_indices``. Series IDs and
        names are ``None`` when they weren't explicitly configured.

        ``data_type`` is ``"main"`` (used when ECharts omits ``dataType``),
        ``"node"``, or ``"edge"``.

        ``data_indices`` is sorted and series-local. For a dataset without
        transforms, it addresses ``dataset.source`` rows. With a ``filter``
        transform, it gives positions among the filtered rows, which keep their
        source order. For inline series, it addresses ``series.data``. In
        tree, treemap, and sunburst series with nested ``children``, items are
        numbered depth-first from zero, each parent before its children. For
        graph series, ``data_type="node"`` addresses ``data`` and
        ``data_type="edge"`` addresses ``links``.

    areas : list[dict[str, Any]]
        The active brush regions. Each entry contains ``brush_index``,
        ``brush_type``, and ``coord_range``. ``brush_type`` is ECharts'
        ``"rect"``, ``"lineX"``, ``"lineY"``, or ``"polygon"``. The shape of
        ``coord_range`` depends on that type: ``"rect"`` uses
        ``[[x0, x1], [y0, y1]]``; ``"lineX"`` and ``"lineY"`` use
        ``[start, end]``; ``"polygon"`` uses ``[[x, y], ...]``. Category-axis
        coordinates are ordinal positions and can include half-indices such
        as ``[0.5, 3.5]``. Regions that ECharts only describes in pixel space
        are omitted, since their geometry can't be mapped back to your data.

    Example
    -------
    Selecting points and a rect brush returns a grouped, series-local payload:

    >>> {
    ...     "selected": [
    ...         {
    ...             "series_index": 0,
    ...             "series_id": "sales",
    ...             "series_name": "Sales",
    ...             "data_type": "main",
    ...             "data_indices": [1, 2, 3],
    ...         },
    ...     ],
    ...     "areas": [
    ...         {
    ...             "brush_index": 0,
    ...             "brush_type": "rect",
    ...             "coord_range": [[0, 2], [10, 20]],
    ...         },
    ...     ],
    ... }

    If ``event`` is the return value of ``st.echarts_chart`` and ``df`` holds
    the data of a single series, filter it with:

    >>> rows = (
    ...     event.selection.selected[0]["data_indices"]
    ...     if event.selection.selected
    ...     else []
    ... )
    >>> filtered_df = df.iloc[rows]

    """

    selected: list[dict[str, Any]]
    areas: list[dict[str, Any]]

    @overload
    def __getitem__(self, key: Literal["selected"]) -> list[dict[str, Any]]: ...

    @overload
    def __getitem__(self, key: Literal["areas"]) -> list[dict[str, Any]]: ...

    @overload
    def __getitem__(self, key: Any) -> Any: ...

    def __getitem__(self, key: Any) -> Any:
        return super().__getitem__(key)


class EChartsState(ReadOnlyAttributeDictionary):
    """
    The schema for the ECharts chart event state.

    To use this type in an annotation, import it from ``streamlit.typing``.

    The event state is stored in a read-only dictionary-like object that
    supports both key and attribute notation. To set or clear a selection from
    Python, assign a dictionary with the same schema to the chart's key in
    Session State.

    Only selection events are supported at this time.

    ``selection`` is the Streamlit-normalized payload described by
    ``EChartsSelectionState``, not a raw ECharts event.

    Attributes
    ----------
    selection : dict
        The state of the ``on_select`` event. This attribute returns a
        dictionary-like object that supports both key and attribute notation.
        The attributes are described by the ``EChartsSelectionState`` dictionary
        schema.

    Example
    -------
    The event state wraps that selection payload:

    >>> {
    ...     "selection": {
    ...         "selected": [
    ...             {
    ...                 "series_index": 0,
    ...                 "series_id": "sales",
    ...                 "series_name": "Sales",
    ...                 "data_type": "main",
    ...                 "data_indices": [1, 2, 3],
    ...             },
    ...         ],
    ...         "areas": [
    ...             {
    ...                 "brush_index": 0,
    ...                 "brush_type": "rect",
    ...                 "coord_range": [[0, 2], [10, 20]],
    ...             },
    ...         ],
    ...     }
    ... }

    """

    selection: EChartsSelectionState

    # ReadOnlyAttributeDictionary routes attribute access through __getitem__,
    # so the override below is enough to return EChartsSelectionState. Use
    # dict.__getitem__ for the selection key so the read-only base class does
    # not re-wrap the already-typed nested instance.
    @overload
    def __getitem__(self, key: Literal["selection"]) -> EChartsSelectionState: ...

    @overload
    def __getitem__(self, key: Any) -> Any: ...

    def __getitem__(self, key: Any) -> Any:
        if key == "selection":
            item = dict.__getitem__(self, key)
            if not isinstance(item, EChartsSelectionState):
                item = EChartsSelectionState(item)
                # Cache via dict.__setitem__ — ReadOnlyAttributeDictionary
                # blocks normal mutation, but storing the wrapped instance
                # keeps identity stable across accesses.
                dict.__setitem__(self, key, item)
            return item
        return super().__getitem__(key)


class EChartsSelectionStateInput(TypedDict, total=False):
    """The ``selection`` dictionary accepted by ``selection_default`` and Session State assignments."""

    selected: list[dict[str, Any]]
    areas: list[dict[str, Any]]


class EChartsStateInput(TypedDict):
    """Input for ``selection_default`` and Session State selection assignments."""

    selection: EChartsSelectionStateInput


@dataclass
class EChartsChartSelectionSerde:
    """Serialize and deserialize the ECharts chart selection state."""

    # Validated ``selection_default`` as JSON.
    selection_default: str | None = None
    # ``deserialize`` sets this when the browser's value is a hit report: the
    # selection that Python set, completed with the items its areas cover.
    # ``echarts_chart`` skips ``on_select`` for it because the user did not
    # trigger a selection change. The mark is not part of the public state.
    is_hit_report: bool = False

    def deserialize(self, ui_value: str | None) -> EChartsState:
        empty_selection_state: dict[str, Any] = {
            "selection": {
                "selected": [],
                "areas": [],
            },
        }

        json_value = self.selection_default if ui_value is None else ui_value
        selection_state: Any = (
            empty_selection_state if json_value is None else json.loads(json_value)
        )
        self.is_hit_report = (
            ui_value is not None and selection_state.pop("is_hit_report", False) is True
        )

        if "selection" not in selection_state:  # pragma: no cover - defensive
            selection_state = empty_selection_state
        else:
            selection_state["selection"].setdefault("selected", [])
            selection_state["selection"].setdefault("areas", [])

        # Eagerly wrap selection so bracket access returns a stable typed
        # instance instead of creating a shallow copy on every access.
        selection_state["selection"] = EChartsSelectionState(
            selection_state["selection"]
        )
        return EChartsState(selection_state)

    def serialize(self, selection_state: EChartsState) -> str:
        # The selection state is already JSON-clean (produced by the frontend or
        # by ``_validate_selection_state``), so no ``default`` fallback is needed.
        return json.dumps(selection_state)


def _js_callback_error() -> StreamlitAPIException:
    return StreamlitAPIException(
        "The provided ECharts spec contains JavaScript callbacks (e.g. "
        "`function` values or `JsCode`), which `st.echarts_chart` does not "
        "support. Only JSON-compatible option objects are supported. Use "
        "ECharts string-template formatters instead of JavaScript functions.",
        error_id="echarts-js-callbacks-not-supported",
    )


def _unparsed_suffix_looks_like_js_callback(raw: str, ex: BaseException) -> bool:
    """True if a parse failure looks like a JS function rather than bad JSON.

    Restricts the search to the unparsed suffix so a ``=>`` or ``function (``
    inside an already-consumed JSON string (for example an unterminated object
    whose title text contains ``=>``) is not misreported as a callback.
    """
    start = ex.pos if isinstance(ex, json.JSONDecodeError) else 0
    rest = raw[start:]
    return _BARE_JS_FUNCTION.search(rest) is not None or "=>" in rest


def _contains_pyecharts_jscode(value: Any) -> bool:
    """True if any string value is a pyecharts ``JsCode`` encoding.

    ``pyecharts`` wraps JavaScript as ``--x_x--<code>--x_x--``. A label that
    merely contains the sentinel text is not a callback.
    """
    if isinstance(value, str):
        stripped = value.strip()
        return (
            stripped.startswith(_PYECHARTS_JSCODE_SENTINEL)
            and stripped.endswith(_PYECHARTS_JSCODE_SENTINEL)
            and len(stripped) > 2 * len(_PYECHARTS_JSCODE_SENTINEL)
        )
    if isinstance(value, dict):
        return any(_contains_pyecharts_jscode(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_pyecharts_jscode(item) for item in value)
    return False


def _loads_json_option(raw: str) -> Any:
    """Parse a raw JSON option string, raising a helpful error on failure."""
    try:
        option = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError) as ex:
        if _unparsed_suffix_looks_like_js_callback(raw, ex):
            raise _js_callback_error() from ex
        raise StreamlitAPIException(
            "The provided ECharts spec could not be parsed as JSON. "
            "`st.echarts_chart` only supports JSON-compatible option objects.",
            error_id="echarts-spec-invalid-json",
        ) from ex
    # ``dump_options_with_quotes`` produces valid JSON whose string values
    # still embed the ``--x_x--`` JsCode encoding. Detect that on parsed
    # values so a title that merely mentions the sentinel is accepted.
    if _contains_pyecharts_jscode(option):
        raise _js_callback_error()
    return option


def _convert_single_dataset(
    dataset: dict[str, Any], arrow_datasets: dict[str, bytes]
) -> None:
    """Replace a single ``dataset`` dict's dataframe-like ``source`` in place.

    The serialized table is added to ``arrow_datasets`` under its content
    hash, and ``source`` becomes a ``{"name": <hash>}`` reference to it, so
    identical frames share one entry.
    """
    source = dataset.get("source")
    if source is None or not dataframe_util.is_dataframe_like(source):
        return

    # Dataframe and PyArrow conversions raise plain TypeError and ValueError
    # for unsupported values, such as duplicate pandas column names.
    conversion_errors: tuple[type[BaseException], ...] = (
        StreamlitDataframeConversionError,
        *dataframe_util.get_arrow_conversion_errors(),
        TypeError,
        ValueError,
    )
    try:
        data_bytes = dataframe_util.convert_anything_to_arrow_bytes(source)
    except conversion_errors as ex:
        raise StreamlitDataframeConversionError(
            "The provided ECharts `dataset.source` could not be converted for "
            "display. Convert or drop the columns that cannot be serialized "
            "(for example, cast object columns to strings, or call "
            f"`.sparse.to_dense()` on sparse columns).\n\n{ex}",
            error_id="echarts-dataset-not-arrow-serializable",
        ) from ex

    name = calc_hash(data_bytes)
    arrow_datasets.setdefault(name, data_bytes)
    dataset["source"] = {"name": name}


def _iter_sequence_entries(value: Any, key: str) -> Iterator[Any]:
    """Yield entries of a list-valued option key, or raise if it is malformed."""
    if value is None:
        return
    if not isinstance(value, (list, tuple)):
        raise StreamlitAPIException(
            f"The provided ECharts spec has a `{key}` value that is not a list. "
            "`st.echarts_chart` only supports JSON-compatible option objects.",
            error_id="echarts-spec-invalid-structure",
        )
    yield from value


def _iter_media_options(option: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield each ``media[*].option`` override on an option object."""
    for media_entry in _iter_sequence_entries(option.get("media"), "media"):
        if isinstance(media_entry, dict):
            media_option = media_entry.get("option")
            if isinstance(media_option, dict):
                yield media_option


def _iter_option_variants(option: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield the option itself plus timeline and media variants.

    Timeline specs keep the chart under ``baseOption`` and per-tick overrides
    under ``options``. Responsive specs keep breakpoint overrides under
    ``media[*].option``. Series and datasets can live in any of those places.
    """
    yield option
    yield from _iter_media_options(option)
    base_option = option.get("baseOption")
    if isinstance(base_option, dict):
        yield base_option
        yield from _iter_media_options(base_option)
    for timeline_option in _iter_sequence_entries(option.get("options"), "options"):
        if isinstance(timeline_option, dict):
            yield timeline_option
            yield from _iter_media_options(timeline_option)


def _iter_config_entries(value: Any) -> Iterator[dict[str, Any]]:
    """Yield the dicts of a value that is one dict or a list or tuple of dicts.

    Used for option keys such as ``series`` and ``tooltip``.
    """
    if isinstance(value, dict):
        yield value
    elif isinstance(value, (list, tuple)):
        for entry in value:
            if isinstance(entry, dict):
                yield entry


def _author_aria_label_description(option: dict[str, Any]) -> str | None:
    """Return a non-empty author ``aria.label.description`` if present.

    Walks top-level, timeline, and media option variants. Empty or
    whitespace-only descriptions are ignored.
    """
    for variant in _iter_option_variants(option):
        aria = variant.get("aria")
        if not isinstance(aria, dict):
            continue
        label = aria.get("label")
        if not isinstance(label, dict):
            continue
        description = label.get("description")
        if isinstance(description, str) and description.strip():
            return description
    return None


def _iter_series(option: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield every series config across top-level, timeline, and media variants."""
    for variant in _iter_option_variants(option):
        yield from _iter_config_entries(variant.get("series"))


def _enables_selection(option: dict[str, Any]) -> bool:
    """Return whether the spec configures a selection ECharts can emit.

    Selection is opt-in through the user's own option keys: ``selectedMode`` on
    a series for point selection, or a ``brush`` component for region selection.
    A ``toolbox`` brush feature counts too, since it drives the same brush
    events. Only ``series`` entries are inspected, so ``legend.selectedMode``
    (a different feature that happens to share the name) is not mistaken for
    data selection.
    """
    for variant in _iter_option_variants(option):
        if "brush" in variant:
            return True
        toolbox = variant.get("toolbox")
        # ECharts accepts a single toolbox or a list/tuple of them.
        for entry in toolbox if isinstance(toolbox, (list, tuple)) else [toolbox]:
            if (
                isinstance(entry, dict)
                and isinstance(feature := entry.get("feature"), dict)
                and "brush" in feature
            ):
                return True

    return any(series.get("selectedMode") for series in _iter_series(option))


def _invalid_selection_error(problem: str) -> StreamlitAPIException:
    return StreamlitAPIException(
        f"Invalid `st.echarts_chart` selection: {problem} Use the same schema that "
        "the chart returns, for example "
        '`{"selection": {"selected": [{"series_index": 0, "data_indices": [2]}], '
        '"areas": []}}`.',
        error_id="echarts-invalid-selection-state",
    )


def _is_index(value: Any) -> TypeGuard[int]:
    return is_int(value) and int(value) >= 0


def _to_coordinate(value: Any) -> int | float:
    """Convert a coordinate to a plain ``int`` or ``float``, or raise if it is not a finite number."""
    if not isinstance(value, bool) and isinstance(value, Real) and math.isfinite(value):
        return int(value) if isinstance(value, Integral) else float(value)
    raise _invalid_selection_error(
        f"`coord_range` must contain finite numbers, but got {value!r}. Use epoch "
        "milliseconds on a time axis and category positions on a category axis."
    )


def _to_list_if_array(value: Any) -> Any:
    """Convert array-like inputs (NumPy arrays, pandas Series/Index) via ``tolist()``."""
    if not isinstance(value, (bytes, bytearray, memoryview)):
        tolist = getattr(value, "tolist", None)
        if callable(tolist):
            return tolist()
    return value


def _normalize_coord_range(value: Any, brush_type: Any) -> list[Any]:
    """Return ``coord_range`` as plain lists, or raise if it doesn't fit the brush."""
    if not isinstance(brush_type, str) or brush_type not in {
        "rect",
        "lineX",
        "lineY",
        "polygon",
    }:
        raise _invalid_selection_error(
            "`brush_type` must be 'rect', 'lineX', 'lineY', or 'polygon', but got "
            f"{brush_type!r}."
        )

    is_line = brush_type in {"lineX", "lineY"}
    value = _to_list_if_array(value)
    # Line brushes take a single pair of numbers, the others a list of pairs.
    pairs = [value] if is_line else value
    if not isinstance(pairs, (list, tuple)):
        raise _invalid_selection_error(
            f"the `coord_range` of a `{brush_type}` area doesn't have the right shape."
        )
    normalized_pairs = [_to_list_if_array(pair) for pair in pairs]
    if (
        not all(
            isinstance(pair, (list, tuple)) and len(pair) == 2
            for pair in normalized_pairs
        )
        or (brush_type == "rect" and len(normalized_pairs) != 2)
        or (brush_type == "polygon" and len(normalized_pairs) < 3)
    ):
        raise _invalid_selection_error(
            f"the `coord_range` of a `{brush_type}` area doesn't have the right shape."
        )
    coordinates = [[_to_coordinate(item) for item in pair] for pair in normalized_pairs]
    return coordinates[0] if is_line else coordinates


def _get_selection_entries(selection: dict[str, Any], key: str) -> list[dict[str, Any]]:
    entries = selection.get(key, [])
    if not isinstance(entries, (list, tuple)) or not all(
        isinstance(entry, dict) for entry in entries
    ):
        raise _invalid_selection_error(f"`{key}` must be a list of dictionaries.")
    return list(entries)


def _count_series_items(series: dict[str, Any], data_type: str) -> int | None:
    """Return how many items a series lists inline, or ``None`` if unknown.

    Leaves range checks to the browser for ``dataset`` rows and nested tree
    items, whose item counts aren't visible in ``series.data``.
    """
    if series.get("type") in {"tree", "treemap", "sunburst"}:
        return None
    if data_type == "edge":
        items = series.get("links", series.get("edges"))
    elif data_type == "node":
        items = series.get("data", series.get("nodes"))
    else:
        items = series.get("data")
    return len(items) if isinstance(items, (list, tuple)) else None


def _get_series_label(value: Any) -> str | int | float | None:
    """Return a configured series ``id`` or ``name`` as the browser reports it."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    return value if value != "" else None


def _to_component_key(value: Any) -> str | None:
    """Convert an ECharts component ``id`` or ``name`` to its string key."""
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def _brush_has_single_target(option: dict[str, Any], brush: dict[str, Any]) -> bool:
    """Return whether a brush covers exactly one Cartesian grid.

    A public area has no field for the grid it was drawn in, so it can only
    be redrawn when the brush leaves no choice. Keep in sync with
    ``getBrushBinding`` in
    ``frontend/lib/src/components/elements/EChartsChart/selectionModel.ts``.
    """
    grid_entries = list(_iter_config_entries(option.get("grid")))
    implicit_grid_count = 1 if ("xAxis" in option or "yAxis" in option) else 0
    grid_count = max(len(grid_entries), implicit_grid_count)

    def get_targets(component_key: str, entries: list[dict[str, Any]]) -> list[int]:
        index_option = brush.get(f"{component_key}Index")
        id_option = brush.get(f"{component_key}Id")
        name_option = brush.get(f"{component_key}Name")
        if index_option is None and id_option is None and name_option is None:
            return []
        if index_option == "none" or index_option is False:
            return []
        max_count = grid_count if component_key == "grid" else len(entries)
        if index_option == "all":
            return list(range(max_count))
        if index_option is not None:
            raw_targets = (
                index_option
                if isinstance(index_option, (list, tuple))
                else [index_option]
            )
            return [
                int(item)
                for item in raw_targets
                if _is_index(item) and int(item) < max_count
            ]
        attr = "id" if id_option is not None else "name"
        raw_keys = id_option if id_option is not None else name_option
        raw_key_list = raw_keys if isinstance(raw_keys, (list, tuple)) else [raw_keys]
        target_keys = {
            key for item in raw_key_list if (key := _to_component_key(item)) is not None
        }
        if not target_keys:
            return []
        return [
            i
            for i, entry in enumerate(entries)
            if _to_component_key(entry.get(attr)) in target_keys
        ]

    grid_index_by_id: dict[str, int] = {}
    for i, grid in enumerate(grid_entries):
        if (grid_key := _to_component_key(grid.get("id"))) is not None:
            grid_index_by_id.setdefault(grid_key, i)

    def resolve_axis_grid(axis: dict[str, Any]) -> int | None:
        grid_index = axis.get("gridIndex")
        if grid_index is not None:
            return (
                int(grid_index)
                if _is_index(grid_index) and int(grid_index) < grid_count
                else None
            )
        if (grid_key := _to_component_key(axis.get("gridId"))) is not None:
            return grid_index_by_id.get(grid_key)
        return 0 if grid_count > 0 else None

    grids = set(get_targets("grid", grid_entries))
    for component_key in ("xAxis", "yAxis"):
        axes = list(_iter_config_entries(option.get(component_key)))
        for index in get_targets(component_key, axes):
            resolved_grid = resolve_axis_grid(axes[index])
            if resolved_grid is not None:
                grids.add(resolved_grid)
    return len(grids) == 1


def _validate_areas(
    entries: list[dict[str, Any]],
    option: dict[str, Any],
    can_check_entries: bool,
    dropped: list[str],
) -> list[dict[str, Any]]:
    """Complete the ``areas`` entries, leaving out those the chart can't draw.

    Appends the reason for each entry it leaves out to ``dropped``.
    """
    brushes = list(_iter_config_entries(option.get("brush")))
    areas: list[dict[str, Any]] = []
    for area in entries:
        brush_index = area.get("brush_index", 0)
        if not _is_index(brush_index):
            raise _invalid_selection_error(
                "`brush_index` must be a non-negative integer."
            )
        brush_type = area.get("brush_type")
        coord_range = _normalize_coord_range(area.get("coord_range"), brush_type)
        if can_check_entries:
            if brush_index >= len(brushes):
                dropped.append(f"the chart has no `brush` with index {brush_index}")
                continue
            if not _brush_has_single_target(option, brushes[brush_index]):
                dropped.append(
                    f"`brush` {brush_index} must target exactly one Cartesian grid "
                    "(for example, with `xAxisIndex` or `xAxisId`) to place an area"
                )
                continue
        areas.append(
            {
                "brush_index": int(brush_index),
                "brush_type": brush_type,
                "coord_range": coord_range,
            }
        )
    return sorted(areas, key=itemgetter("brush_index"))


def _validate_selected(
    entries: list[dict[str, Any]],
    option: dict[str, Any],
    can_check_entries: bool,
    dropped: list[str],
    *,
    has_areas: bool,
) -> list[dict[str, Any]]:
    """Merge the ``selected`` entries into one complete entry per series and data type.

    Leaves out items the chart can't select and appends the reasons to
    ``dropped``. With ``has_areas``, ``selected`` can also list the items that the
    areas cover, and those don't depend on ``selectedMode``.
    """
    all_series = list(_iter_config_entries(option.get("series")))
    indices_by_group: dict[tuple[int, str], set[int]] = {}
    for entry in entries:
        series_index = entry.get("series_index")
        data_indices = _to_list_if_array(entry.get("data_indices"))
        if not _is_index(series_index):
            raise _invalid_selection_error(
                "each `selected` entry needs a non-negative integer `series_index`."
            )
        if not isinstance(data_indices, (list, tuple)) or not all(
            _is_index(index) for index in data_indices
        ):
            raise _invalid_selection_error(
                "`data_indices` must be a list of non-negative integers."
            )
        series_index = int(series_index)
        series = all_series[series_index] if series_index < len(all_series) else {}
        is_linked = series.get("type") in {"graph", "sankey", "chord"}
        data_type = entry.get("data_type", "node" if is_linked else "main")
        if data_type not in _SELECTION_DATA_TYPES:
            raise _invalid_selection_error(
                f"`data_type` must be 'main', 'node', or 'edge', but got {data_type!r}."
            )

        indices = {int(index) for index in data_indices}
        if can_check_entries:
            if series_index >= len(all_series):
                dropped.append(f"the chart has no series with index {series_index}")
                continue
            if not series.get("selectedMode") and not has_areas:
                dropped.append(f"series {series_index} doesn't set `selectedMode`")
                continue
            if not is_linked and data_type != "main":
                dropped.append(
                    f"series {series_index} doesn't have items of type '{data_type}'"
                )
                continue
            if is_linked and data_type == "main":
                data_type = "node"
            count = _count_series_items(series, data_type)
            if count is not None and any(index >= count for index in indices):
                dropped.append(
                    f"series {series_index} has only {count} items of type "
                    f"'{data_type}'"
                )
                indices = {index for index in indices if index < count}
        if indices:
            indices_by_group.setdefault((series_index, data_type), set()).update(
                indices
            )

    selected: list[dict[str, Any]] = []
    seen_single_series: set[int] = set()
    for series_index, data_type in sorted(
        indices_by_group,
        key=lambda group: (group[0], _SELECTION_DATA_TYPES.index(group[1])),
    ):
        series = all_series[series_index] if can_check_entries else {}
        merged_indices = sorted(indices_by_group[series_index, data_type])
        is_single = series.get("selectedMode") in {True, "single"}
        if is_single and not has_areas:
            if series_index in seen_single_series:
                dropped.append(f"series {series_index} allows only one selected item")
                continue
            seen_single_series.add(series_index)
            if len(merged_indices) > 1:
                dropped.append(f"series {series_index} allows only one selected item")
                merged_indices = merged_indices[:1]
        selected.append(
            {
                "series_index": series_index,
                "series_id": _get_series_label(series.get("id")),
                "series_name": _get_series_label(series.get("name")),
                "data_type": data_type,
                "data_indices": merged_indices,
            }
        )
    return selected


def _validate_selection_state(value: Any, option: dict[str, Any]) -> dict[str, Any]:
    """Validate a selection set from Python and complete it to the public schema.

    Parameters
    ----------
    value
        The selection from ``selection_default`` or Session State. Typed as
        ``Any`` because users can assign arbitrary values.
    option
        The normalized ECharts option the selection applies to.

    Returns
    -------
    dict
        The selection as plain JSON values, in the form the browser reports.
        Drops and logs entries that don't fit the chart.

    Raises
    ------
    StreamlitAPIException
        If the value doesn't follow the selection schema.
    """
    if not isinstance(value, dict) or not isinstance(value.get("selection"), dict):
        raise _invalid_selection_error(
            "it must be a dictionary with a `selection` dictionary."
        )
    selected_entries = _get_selection_entries(value["selection"], "selected")
    area_entries = _get_selection_entries(value["selection"], "areas")

    # Timeline and media variants can replace the series and brushes, and only
    # the browser knows which variant is active. Without them, entries can be
    # checked against the option.
    can_check_entries = not (
        {"baseOption", "options", "media", "timeline"} & option.keys()
    )
    dropped: list[str] = []
    areas = _validate_areas(area_entries, option, can_check_entries, dropped)
    selected = _validate_selected(
        selected_entries, option, can_check_entries, dropped, has_areas=bool(areas)
    )

    if dropped:
        _LOGGER.warning(
            "Ignored parts of an `st.echarts_chart` selection that don't fit the "
            "chart: %s.",
            "; ".join(dict.fromkeys(dropped)),
            stack_info=True,
        )
    return {"selection": {"selected": selected, "areas": areas}}


def _validate_supported_features(option: dict[str, Any]) -> None:
    """Reject option features that v1 cannot render.

    ECharts fails these late and unhelpfully — GL series draw nothing at all and
    only log to the browser console, while geo charts raise an internal
    ``TypeError`` — so they are caught here where the message can name the cause.
    """
    uses_geo = any(
        "geo" in variant for variant in _iter_option_variants(option)
    ) or any(series.get("coordinateSystem") == "geo" for series in _iter_series(option))

    gl_components = sorted(
        component
        for variant in _iter_option_variants(option)
        for component in _GL_COMPONENT_KEYS & variant.keys()
    )
    if gl_components:
        raise StreamlitAPIException(
            f"The provided ECharts spec uses the `{gl_components[0]}` component, "
            "which requires the ECharts GL extension. `st.echarts_chart` does not "
            "support 3D or WebGL charts.",
            error_id="echarts-gl-series-not-supported",
        )

    for series in _iter_series(option):
        series_type = series.get("type")
        if series_type in _GL_SERIES_TYPES:
            raise StreamlitAPIException(
                f"The provided ECharts spec uses the `{series_type}` series, which "
                "requires the ECharts GL extension. `st.echarts_chart` does not "
                "support 3D or WebGL charts.",
                error_id="echarts-gl-series-not-supported",
            )
        if isinstance(series_type, str) and (
            extension := _EXTENSION_SERIES_TYPES.get(series_type)
        ):
            raise StreamlitAPIException(
                f"The provided ECharts spec uses the `{series_type}` series, which "
                f"requires the `{extension}` extension. `st.echarts_chart` bundles "
                "only core ECharts, so this chart would render empty.",
                error_id="echarts-extension-series-not-supported",
            )
        if series_type == "map":
            uses_geo = True
        if series_type == "custom":
            raise StreamlitAPIException(
                "The provided ECharts spec uses a `custom` series, which requires "
                "a JavaScript `renderItem` callback. `st.echarts_chart` only "
                "supports JSON-compatible option objects, so custom series are not "
                "supported.",
                error_id="echarts-custom-series-not-supported",
            )

    if uses_geo:
        raise StreamlitAPIException(
            "The provided ECharts spec uses a map or geo coordinate system, which "
            "requires registering GeoJSON map data. `st.echarts_chart` does not "
            "support map charts.",
            error_id="echarts-map-charts-not-supported",
        )


def _iter_tooltips(option: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield top-level and series tooltip configs across option variants.

    Skips per-data-item tooltips, which the frontend does not convert either.
    """
    for variant in _iter_option_variants(option):
        yield from _iter_config_entries(variant.get("tooltip"))
    for series in _iter_series(option):
        yield from _iter_config_entries(series.get("tooltip"))


def _is_printf_format(value: str) -> bool:
    """Whether ``value`` parses as printf and has at least one placeholder.

    A string without a placeholder (an escaped ``%%`` is not one) would print
    the same text for every value.
    """
    has_placeholder = False
    position = 0
    while position < len(value):
        token = _PRINTF_TOKEN.match(value, position)
        if token is None:
            return False
        has_placeholder = has_placeholder or token["placeholder"] is not None
        position = token.end()
    return has_placeholder


def _is_number_format(value: Any) -> bool:
    """Whether ``value`` is a named number format or a printf-style string."""
    return isinstance(value, str) and (
        value in _NAMED_NUMBER_FORMATS or _is_printf_format(value)
    )


def _warn_on_unsupported_value_formatters(option: dict[str, Any]) -> None:
    """Log tooltip ``valueFormatter`` values that are not number formats.

    ECharts only accepts a function there, which a JSON spec cannot carry, so
    Streamlit reads a string as a number format. The frontend drops any other
    value and keeps the default tooltip formatting, so the chart still renders.
    """
    for tooltip in _iter_tooltips(option):
        value_formatter = tooltip.get("valueFormatter")
        if value_formatter is None or _is_number_format(value_formatter):
            continue
        message = (
            "The provided ECharts spec sets a tooltip `valueFormatter` of "
            f"{value_formatter!r}, which is not a number format, so Streamlit "
            "ignores it and uses the default tooltip formatting. Use a named "
            'format such as "dollar" or "compact", or a printf-style string '
            'such as "%.2f" (for example, "%.2f €" instead of "{value} €").'
        )
        _LOGGER.warning("%s", message, stack_info=True)


def _iter_label_formatters(option: dict[str, Any]) -> Iterator[Any]:
    """Yield the formatters of the labels that take number formats.

    Covers ``axisLabel`` and ``axisPointer.label`` of each axis and ``label``
    and ``endLabel`` of each series across option variants, the same locations
    the frontend converts.
    """
    for variant in _iter_option_variants(option):
        labels: list[Any] = []
        for axis_key in _NUMBER_FORMAT_AXIS_KEYS:
            for axis in _iter_config_entries(variant.get(axis_key)):
                labels.append(axis.get("axisLabel"))
                axis_pointer = axis.get("axisPointer")
                if isinstance(axis_pointer, dict):
                    labels.append(axis_pointer.get("label"))
        for series in _iter_config_entries(variant.get("series")):
            labels.extend((series.get("label"), series.get("endLabel")))
        for label in labels:
            if isinstance(label, dict):
                yield label.get("formatter")


def _warn_on_malformed_label_number_formats(option: dict[str, Any]) -> None:
    """Log label formatters with an unescaped ``%`` that aren't number formats.

    This covers formatters that are neither a number format nor an ECharts
    template. ECharts prints such a string literally on every tick or label,
    so it is likely a mistyped number format.
    """
    for formatter in _iter_label_formatters(option):
        if (
            not isinstance(formatter, str)
            or "{" in formatter
            or "%" not in formatter.replace("%%", "")
            or _is_number_format(formatter)
        ):
            continue
        message = (
            "The provided ECharts spec sets an axis or series label `formatter` "
            f"of {formatter!r}, which is neither a number format nor an ECharts "
            "template, so ECharts shows it as literal text. Use a named format "
            'such as "percent", a printf-style string such as "%.1f%%", or a '
            'template such as "{value}%".'
        )
        _LOGGER.warning("%s", message, stack_info=True)


def _convert_datasets_in_variant(
    option: dict[str, Any], arrow_datasets: dict[str, bytes]
) -> None:
    """Convert dataframe-like ``dataset.source`` values on a single option variant."""
    dataset = option.get("dataset")
    if isinstance(dataset, dict):
        _convert_single_dataset(dataset, arrow_datasets)
    elif isinstance(dataset, (list, tuple)):
        for entry in dataset:
            if isinstance(entry, dict):
                _convert_single_dataset(entry, arrow_datasets)


def _convert_dataset_sources(option: dict[str, Any]) -> dict[str, bytes]:
    """Replace dataframe-like ``dataset.source`` values with named Arrow datasets.

    ECharts' ``dataset`` can be a single object or a list/tuple of objects;
    both are supported here (mirroring how ``st.vega_lite_chart`` ingests
    dataframes). Timeline specs nest datasets under ``baseOption`` and per-tick
    ``options``, and responsive specs nest them under ``media[*].option``, so
    those variants are converted too.

    Returns the Arrow IPC bytes of each distinct frame keyed by the name left
    in its ``source``, in the order the frames were first found.
    """
    arrow_datasets: dict[str, bytes] = {}
    for variant in _iter_option_variants(option):
        _convert_datasets_in_variant(variant, arrow_datasets)
    return arrow_datasets


def _copy_option_for_normalization(value: Any) -> Any:
    """Copy option dicts we may mutate, leaving dataframe sources in place.

    A full ``deepcopy`` would copy ``dataset.source`` dataframes (wasted work on
    the conversion path) and fail on deepcopy-unsafe sources that
    ``is_dataframe_like`` otherwise accepts. Primitive arrays such as
    ``series.data`` are shared with the input.
    """
    if isinstance(value, dict):
        copied: dict[str, Any] = {}
        for key, item in value.items():
            if key == "source" and dataframe_util.is_dataframe_like(item):
                copied[key] = item
            else:
                copied[key] = _copy_option_for_normalization(item)
        return copied
    if isinstance(value, (list, tuple)):
        if any(isinstance(item, dict) for item in value):
            copied_items = [_copy_option_for_normalization(item) for item in value]
            return copied_items if isinstance(value, list) else tuple(copied_items)
        return value
    return value


def _normalize_spec(spec: EChartsSpec) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Normalize the ``spec`` input into a JSON-compatible ECharts option dict.

    Accepts a Python ``Mapping``, a JSON string, or a duck-typed ``pyecharts``
    chart (an object with a callable ``dump_options`` method). Dataframe-like
    ``dataset.source`` values are replaced with named Arrow datasets, which are
    returned next to the option (see ``_convert_dataset_sources``).
    """
    if isinstance(spec, str):
        option = _loads_json_option(spec)
    elif isinstance(spec, Mapping):
        # Copy option/dataset dicts before mutation so the user's object is
        # left untouched, without deepcopying dataframe sources.
        option = _copy_option_for_normalization(dict(spec))
    elif callable(getattr(spec, "dump_options", None)):
        # Duck-typed pyecharts chart (detected without importing pyecharts).
        option = _loads_json_option(spec.dump_options())
    else:
        raise StreamlitInvalidParameterTypeError(
            "spec",
            type(spec).__name__,
            ["dict", "str", "pyecharts chart"],
        )

    if not isinstance(option, dict):
        raise StreamlitInvalidParameterTypeError(
            "spec",
            type(option).__name__,
            ["dict"],
            detail="An ECharts spec must be a JSON object (mapping).",
        )

    _validate_supported_features(option)
    _warn_on_unsupported_value_formatters(option)
    _warn_on_malformed_label_number_formats(option)
    arrow_datasets = _convert_dataset_sources(option)
    return option, arrow_datasets


def _to_json_value(value: object) -> object:
    """Convert a non-JSON scalar using the same rules as ``dataset.source``.

    ``json.dumps`` calls this as its ``default`` hook, so it only sees values
    that are not already JSON types. The rules match the frontend's Arrow
    dataset conversion:

    - NumPy scalars become their Python value.
    - Naive datetimes keep their wall-clock time. Timezone-aware ones become
      UTC with a trailing ``Z``.
    - Dates become ``YYYY-MM-DD``.
    - Times become ``HH:mm:ss[.sss]``. Their tzinfo is dropped because a time
      has no date to shift to UTC.
    - Durations become milliseconds.
    - ``Decimal`` becomes a float.

    Missing values, arrays, and other objects raise.
    """
    import numpy as np
    import pandas as pd

    # pd.NaT subclasses datetime, and its isoformat() returns "NaT".
    if value is pd.NaT or (
        isinstance(value, (np.datetime64, np.timedelta64)) and np.isnat(value)
    ):
        raise ValueError("NaT is not JSON-serializable.")
    if isinstance(value, np.datetime64):
        return np.datetime_as_string(value, unit="ms")
    if isinstance(value, np.timedelta64):
        return float(value / np.timedelta64(1, "ms"))
    if isinstance(value, np.generic):
        item = value.item()
        # np.longdouble.item() returns another np.longdouble, which would make
        # json call this hook forever.
        if isinstance(item, np.generic):
            raise TypeError(f"{type(value).__name__} is not JSON-serializable.")
        return item
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            return value.isoformat(timespec="milliseconds")
        utc_value = value.astimezone(UTC).replace(tzinfo=None)
        return f"{utc_value.isoformat(timespec='milliseconds')}Z"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        text = value.replace(tzinfo=None).isoformat(timespec="milliseconds")
        return text.removesuffix(".000")
    if isinstance(value, timedelta):
        return value / timedelta(milliseconds=1)
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON-serializable.")


def _find_unserializable_value(value: Any, path: str) -> tuple[str, Any] | None:
    """Return the option path and value of the first value JSON rejects.

    ``None`` if no single value is to blame, for example a non-string dict key.
    """
    if isinstance(value, float):
        return None if math.isfinite(value) else (path, value)
    if value is None or isinstance(value, (str, int)):
        return None
    if isinstance(value, dict):
        for key, item in value.items():
            found = _find_unserializable_value(
                item, f"{path}.{key}" if path else str(key)
            )
            if found is not None:
                return found
        return None
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            found = _find_unserializable_value(item, f"{path}[{index}]")
            if found is not None:
                return found
        return None
    try:
        converted = _to_json_value(value)
    except (TypeError, ValueError):
        return path, value
    # A converted value can still be NaN, for example ``np.float32("nan")``.
    return _find_unserializable_value(converted, path)


def _describe_unserializable_value(value: Any) -> str:
    """Name an unserializable value and suggest the fix."""
    import numpy as np
    import pandas as pd

    if isinstance(value, float):
        name = "NaN" if math.isnan(value) else repr(value)
        return f"`{name}`. Use `None` for missing or non-finite numbers"
    value_type = type(value)
    module = value_type.__module__.split(".")[0]
    type_name = (
        value_type.__qualname__
        if module == "builtins"
        else f"{module}.{value_type.__qualname__}"
    )
    description = f"a `{type_name}`"
    if (
        value is pd.NaT
        or value is pd.NA
        or (isinstance(value, (np.datetime64, np.timedelta64)) and np.isnat(value))
    ):
        return f"{description}. Use `None` for missing values"
    if dataframe_util.is_dataframe_like(value):
        return (
            f"{description}. Only `dataset.source` accepts dataframes and "
            "arrays, so pass the data there"
        )
    if callable(value):
        return (
            f"{description}. Use an ECharts string template such as "
            '`"{b}: {c}"` instead of a callback'
        )
    return f"{description}. Convert it to a plain Python value"


def _serialize_option(option: dict[str, Any]) -> str:
    """Strictly serialize the option dict to JSON for ``proto.spec``.

    NumPy and pandas scalars, datetimes, durations, and ``Decimal`` values are
    converted (see ``_to_json_value``). Everything else the hook rejects (JS
    callbacks, arbitrary objects, arrays, missing values) and non-finite
    numbers, including converted ones, raise a helpful error instead of being
    silently stringified.
    """
    try:
        return json.dumps(
            option, allow_nan=False, separators=(",", ":"), default=_to_json_value
        )
    except (TypeError, ValueError) as ex:
        try:
            unserializable = _find_unserializable_value(option, "")
        except RecursionError:
            # A circular reference has no single offending value to name.
            unserializable = None
        detail = ""
        if unserializable is not None:
            path, value = unserializable
            detail = f" `{path}` is {_describe_unserializable_value(value)}."
        raise StreamlitAPIException(
            f"The provided ECharts spec is not JSON-serializable.{detail} "
            "`st.echarts_chart` only supports JSON-compatible option objects. "
            "NumPy and pandas scalars, datetimes, durations, and `Decimal` "
            "values are converted anywhere in the option. Pass chart data, "
            "including arrays and Series, as a dataframe in `dataset.source`, "
            "which turns missing values into `null`. "
            "Elsewhere (for example `series.data`), use plain Python lists and "
            "`None` for missing values.",
            error_id="echarts-spec-not-json-serializable",
        ) from ex


def _extract_chart_dimension(
    value: Any, library_default: str, parameter: str
) -> int | Literal["stretch"] | None:
    """Resolve a pyecharts chart's own ``InitOpts`` width or height.

    Returns a positive pixel size, ``"stretch"`` for a full-width/height value,
    or ``None`` when Streamlit's own content default should be used instead.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if value > 0 else None
    if not isinstance(value, str):
        return None

    dimension = value.strip()
    if not dimension:
        return None
    if dimension == library_default:
        # pyecharts' own default rather than a size the author chose.
        return None
    if dimension == "100%":
        return "stretch"

    match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*px\s*$", dimension)
    if match:
        pixels = int(float(match.group(1)))
        return pixels if pixels > 0 else None

    # Any other CSS unit (em, vh, a non-100 percentage, ...) has no meaningful
    # translation to Streamlit's sizing, and pyecharts may have set it without
    # the user's involvement, so fall back to the default instead of raising.
    _LOGGER.warning(
        "The pyecharts chart passed to `st.echarts_chart` sets an unsupported "
        "`%s` of %r. Only pixel values and `100%%` are supported, so Streamlit's "
        "default is used instead. Set the `%s` parameter of `st.echarts_chart` "
        "to size the chart explicitly.",
        parameter,
        dimension,
        parameter,
        stack_info=True,
    )
    return None


def _resolve_content_width(width: Width, spec: Any) -> Width:
    """Resolve "content" width, preferring a pyecharts chart's own width.

    For content width, we use a pyecharts chart's explicitly chosen ``width``
    (e.g. ``"640px"``) when there is one; a raw ECharts spec has no intrinsic
    width, so it resolves to a fixed default of 700 pixels.
    """
    if width != "content":
        return width

    dimension = _extract_chart_dimension(
        getattr(spec, "width", None), _PYECHARTS_DEFAULT_WIDTH, "width"
    )
    if dimension is not None:
        return dimension

    return _DEFAULT_CONTENT_WIDTH


def _resolve_content_height(height: Height, spec: Any) -> Height:
    """Resolve "content" height, preferring a pyecharts chart's own height.

    For content height, we use a pyecharts chart's explicitly chosen ``height``
    (e.g. ``"360px"``) when there is one; a raw ECharts spec has no intrinsic
    height, so it resolves to a fixed default of 350 pixels.
    """
    if height != "content":
        return height

    dimension = _extract_chart_dimension(
        getattr(spec, "height", None), _PYECHARTS_DEFAULT_HEIGHT, "height"
    )
    if dimension is not None:
        return dimension

    return _DEFAULT_CONTENT_HEIGHT


def _echarts_data(
    proto: EChartsChartProto, *, coordinates: str
) -> dict[str, Any] | None:
    """Build the agent ``data`` block for an ECharts chart.

    - No Arrow dataset: the option holds all values, so it is reported as
      complete.
    - One dataset: the table is summarized and served like a dataframe, with
      the option (holding its ``{"name": <hash>}`` placeholder) under ``spec``.
    - Several datasets: no single table describes the chart, so none is served.
    """
    datasets = proto.datasets
    if not datasets:
        return agent_data.raw_spec(proto.spec)

    data: dict[str, Any]
    if len(datasets) > 1:
        data = agent_data.unavailable("multiple_datasets")
    else:
        # agent_data.arrow returns None for empty bytes and for bytes that can
        # neither be summarized nor served. A converted dataset is never
        # empty, and in a recording session only server.maxMessageSize
        # prevents serving.
        data = agent_data.arrow(
            datasets[0].data.data, coordinates=coordinates
        ) or agent_data.unavailable("too_large_to_serve")
    spec = agent_data.parse_spec(proto.spec)
    if spec is not None:
        data["spec"] = spec
    return data


class EChartsMixin:
    @overload
    def echarts_chart(
        self,
        spec: EChartsSpec,
        *,
        width: Width = "stretch",
        height: Height = "content",
        theme: Literal["streamlit"] | None = "streamlit",
        key: Key | None = None,
        on_select: Literal["ignore"] = "ignore",
        selection_default: None = None,
        renderer: Literal["canvas", "svg"] = "canvas",
        alt: str | None = None,
    ) -> DeltaGenerator: ...

    @overload
    def echarts_chart(
        self,
        spec: EChartsSpec,
        *,
        width: Width = "stretch",
        height: Height = "content",
        theme: Literal["streamlit"] | None = "streamlit",
        key: Key | None = None,
        # No default: omitted on_select must match the "ignore" overload.
        on_select: Literal["rerun"] | WidgetCallback,
        selection_default: EChartsStateInput | EChartsState | None = None,
        renderer: Literal["canvas", "svg"] = "canvas",
        alt: str | None = None,
    ) -> EChartsState: ...

    @gather_metrics("echarts_chart")
    def echarts_chart(
        self,
        spec: EChartsSpec,
        *,
        width: Width = "stretch",
        height: Height = "content",
        theme: Literal["streamlit"] | None = "streamlit",
        key: Key | None = None,
        on_select: Literal["rerun", "ignore"] | WidgetCallback = "ignore",
        selection_default: EChartsStateInput | EChartsState | None = None,
        renderer: Literal["canvas", "svg"] = "canvas",
        alt: str | None = None,
    ) -> DeltaGenerator | EChartsState:
        r"""Display an interactive Apache ECharts chart.

        `Apache ECharts <https://echarts.apache.org/>`_ is a powerful, open-source
        charting library with a large catalog of chart types (including gauges,
        sunbursts, sankey, graph/network, candlestick, radar, and more).
        Streamlit ships with Apache ECharts 6.1.

        ``st.echarts_chart`` is the recommended command for new charts,
        including dashboards. It follows the app's theme, animates when the
        data changes, and stays fast with large datasets. Add a ``dataZoom``
        component for a zoom slider, and use ``on_select`` with
        ``selectedMode`` or a brush for selections. For a quick chart without
        customization, the built-in chart commands (``st.line_chart``,
        ``st.bar_chart``, ``st.area_chart``, and ``st.scatter_chart``) are a
        shorter alternative.

        To show an ECharts chart in Streamlit, pass an ECharts
        `option object <https://echarts.apache.org/en/option.html>`_ as a Python
        dictionary (the same JSON you would pass to ``setOption`` in JavaScript),
        a JSON string, or a ``pyecharts`` chart instance.

        To chart a dataframe, pass it as ``dataset.source`` instead of
        converting it to lists. Always do this for more than about 1,000 rows.
        For the advantages, see the ``spec`` parameter.

        .. note::
            ``st.echarts_chart`` supports only JSON-compatible option objects.
            Embedding JavaScript callbacks (e.g. ``formatter`` functions or
            ``renderItem``) is not supported. Use ECharts' string templates
            instead (e.g. ``"formatter": "{b}: {c}"``). To format numbers in
            tooltips and labels, see the formatting note below.

            Consequently, three families of ECharts charts are unavailable and
            raise an error: ``custom`` series (which require a ``renderItem``
            callback), map and geo charts (which require registering GeoJSON map
            data), and 3D or WebGL charts from the ECharts GL extension
            (``bar3D``, ``scatter3D``, ``globe``, and similar). For range bars
            such as Gantt charts, use a ``lines`` series with
            ``"coordinateSystem": "cartesian2d"`` and set ``xAxis.min`` and
            ``xAxis.max`` instead of a ``custom`` series.

        .. note::
            Strings in the option object (``title.text``, legend names, labels)
            are rendered by ECharts as plain text. Streamlit markdown does not
            apply inside ``spec``. Put formatted copy in |st.markdown|_ next
            to the chart instead.

            .. |st.markdown| replace:: ``st.markdown``
            .. _st.markdown: https://docs.streamlit.io/develop/api-reference/text/st.markdown

        .. note::
            Streamlit extends some ECharts formatter options so you can
            format tooltips and labels without JavaScript. None of them apply
            to per-item tooltips or labels inside ``series[i].data``:

            - ``valueFormatter`` in ``tooltip`` or ``series[i].tooltip``
              accepts a number format, which formats each value in the
              default tooltip: a named format (``"plain"``,
              ``"localized"``, ``"dollar"``, ``"euro"``, ``"yen"``,
              ``"percent"``, ``"compact"``, ``"scientific"``,
              ``"engineering"``, ``"accounting"``, or ``"bytes"``) or a
              printf-style string (e.g. ``"%,d sessions"``), as in
              |st.metric|_. ``"percent"`` multiplies values by 100. One format
              applies to every value of a series, so use ``encode.tooltip`` to
              choose which dimensions the tooltip shows. For a dataframe
              source, the tooltip shows each of those dimensions on its own
              line, labeled with its column name. Any other value, including
              a malformed printf-style string, is ignored, and the tooltip
              keeps its default formatting.
            - String ``formatter`` templates in tooltips expand the
              ``{@dimension}`` and ``{@[index]}`` placeholders, which ECharts
              otherwise supports only in series labels (e.g.
              ``"{b}: {@[2]} sessions"``). In an axis tooltip, they read the
              first series. Values are inserted as escaped text without a
              number format, while the template itself is HTML, as in any
              other ECharts tooltip string.
            - A string ``axisLabel.formatter`` or ``axisPointer.label.formatter``
              on an axis, and ``label.formatter`` or ``endLabel.formatter`` on
              a series, also accept these number formats (e.g.
              ``{"axisLabel": {"formatter": "percent"}}`` shows ``0.05`` as
              ``5%``). Axis labels format numeric ticks and keep non-numeric
              category names. Series labels format the series value, such as
              the y value of a vertical bar. On pie and funnel series, that's
              the item's value, not its share; use the ``"{d}%"`` template to
              show shares. A string that contains ``{`` stays an ECharts
              template, and ``markPoint`` or ``markLine`` labels aren't
              converted. Any other string that isn't a number format is drawn
              as literal text, and one with an unescaped ``%`` logs a warning.

            .. |st.metric| replace:: ``st.metric``
            .. _st.metric: https://docs.streamlit.io/develop/api-reference/data/st.metric

        .. note::
            To keep large charts fast, Streamlit fills in two ECharts options
            that your ``spec`` doesn't set, counting the items in each series'
            ``data`` or its dataset's ``source``:

            - ``"large": True`` on ``scatter`` series with more than 20,000
              points and ``bar`` series with more than 2,000 bars. ECharts
              then draws each series as a few batched paths, which loads much
              faster. Tooltips still work, but hovering doesn't highlight an
              item and labels aren't drawn. ECharts skips animations at these
              sizes anyway.
            - ``"showSymbol": False`` on ``line`` series with more than 2,000
              points on a value or time axis, where symbols would merge into a
              solid band. An axis tooltip (``"trigger": "axis"``) still marks
              the hovered point.

            Neither applies to charts with selections (``on_select``,
            ``selectedMode``, or a ``brush``) or to series whose ``data`` items
            are objects with their own settings. Large mode also skips charts
            with a ``visualMap`` and series with ``"colorBy": "data"``, and
            ``line`` series keep their symbols with an item tooltip or empty
            values. To opt out, set the option yourself, for example
            ``"large": False``. pyecharts charts always set both, so pass
            ``is_large=True`` or ``is_symbol_show=False`` yourself. For even
            denser lines, ``"sampling": "lttb"`` draws a subset of points that
            keeps the line's shape. Streamlit doesn't set it because it changes
            which points are drawn and shown in tooltips.

        Parameters
        ----------
        spec : dict, str, or pyecharts chart
            The ECharts option object to render. This can be one of the following:

            - A Python ``dict`` matching the ECharts option object structure.
            - A JSON ``str`` (handy for copy-pasting an option from the ECharts
              examples gallery).
            - A ``pyecharts`` chart instance, which is detected through duck
              typing (the presence of a ``dump_options`` method) and converted
              automatically. ``pyecharts`` is not a Streamlit dependency.

            Put chart data in ``dataset.source`` as a dataframe-like object
            (pandas, Polars, PyArrow, and others) rather than as lists in
            ``series.data`` or ``xAxis.data``. Always do this for more than
            about 1,000 rows. Graph, sankey, tree, treemap, sunburst, and other
            series that don't read ``dataset`` take their data in
            ``series.data`` instead. A dataframe source has these advantages:

            - Performance: Streamlit sends the dataframe to the browser as
              Arrow, which is smaller and faster than inline values.
            - Value types: Datetimes become ISO-8601 strings (in UTC if
              timezone-aware), durations become milliseconds, and missing
              values become ``null``. Other non-numeric values use the text
              ``st.dataframe`` shows. Elsewhere in the option, such as in
              ``series.data``, NumPy and pandas scalars, datetimes, durations,
              and ``Decimal`` values are converted the same way (a ``Decimal``
              becomes a float). Arrays and missing values such as ``NaN``,
              ``pd.NaT``, and ``pd.NA`` raise an error instead of becoming
              ``null``.
            - Show data: When the option uses one dataframe, the chart's hover
              toolbar has a **Show data** button that displays it as a table.
              With several dataframes, the button is hidden.

            Streamlit keeps the dataframe's column order through
            ``dataset.dimensions`` when you haven't set it. The dataframe index
            isn't included, so use ``df.reset_index()`` to plot it.

            On a category axis, ECharts reads numbers as 0-based category
            positions, so a marker at ``{"xAxis": 2023}`` doesn't mark the 2023
            category. Pass the label as a string, and cast numeric category
            columns, such as years, with ``.astype(str)``.

        width : "stretch", "content", or int
            The width of the chart element. This can be one of the following:

            - ``"stretch"`` (default): The width of the element matches the
              width of the parent container.
            - ``"content"``: The width of the element matches the width of its
              content, but doesn't exceed the width of the parent container.
              Because an ECharts spec has no intrinsic width, this is a fixed
              default of 700 pixels, unless a ``pyecharts`` chart sets its own
              width through ``InitOpts`` (``pyecharts``' library default is
              ignored, and ``"100%"`` is treated as ``"stretch"``).
            - An integer specifying the width in pixels: The element has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the element matches the width
              of the parent container.

        height : "content", "stretch", or int
            The height of the chart element. This can be one of the following:

            - ``"content"`` (default): The height of the element matches the
              height of its content. Because an ECharts spec has no intrinsic
              height, this is a fixed default of 350 pixels — matching
              ``st.line_chart`` and the other Vega-based charts — unless a
              ``pyecharts`` chart sets its own height through ``InitOpts``
              (``pyecharts``' library default is ignored, and ``"100%"`` is
              treated as ``"stretch"``).
            - ``"stretch"``: The height of the element expands to fill the
              available vertical space in its parent container. When multiple
              elements with stretch height are in the same vertical container,
              they share the available vertical space evenly. In a fixed-height
              container, or a stretch container that fills one, the chart keeps
              no minimum height and can shrink to zero when the other elements
              fill the container. Use an integer height to keep the chart
              visible there. Otherwise, the chart uses its default height
              (350 pixels at the default font size) and still grows to match
              a taller sibling.
            - An integer specifying the height in pixels: The element has a
              fixed height.

        theme : "streamlit" or None
            The theme of the chart. If ``theme`` is ``"streamlit"`` (default),
            Streamlit applies its own colors, fonts, and plot layout. If
            ``theme`` is ``None``, Streamlit leaves your ``spec``'s styling
            untouched and uses ECharts' built-in default theme. Two defaults
            still apply: ``aria.enabled`` stays on unless you set ``aria``, so
            the chart keeps a screen-reader description, and a display-only
            chart (``on_select="ignore"``) with no ``series.cursor`` gets the
            ``"default"`` cursor so it doesn't look clickable.

            The ``"streamlit"`` theme can be partially customized through the
            configuration options ``theme.chartCategoricalColors``,
            ``theme.chartSequentialColors``, and
            ``theme.chartDivergingColors``. A ``visualMap`` without ``inRange``
            or ``color`` uses ``theme.chartSequentialColors``, or
            ``theme.chartDivergingColors`` when every such ``visualMap`` in
            the chart has a ``min`` and ``max`` centered on zero (for example
            ``-1`` and ``1``). Selected items are outlined in the theme's text
            color, except pie slices, which move out of the pie. Font
            configuration options are also applied, and long tooltip numbers
            are shortened unless you set ``tooltip.valueFormatter`` or
            ``tooltip.formatter`` (see the formatting note above). Time, value,
            and log axes hide tick labels that would overlap. To show every
            label on an axis, add ``"hideOverlap": False`` to its
            ``axisLabel``. Unstacked bars without negative values get rounded
            outer corners that scale with the ``theme.baseRadius``
            configuration option. To keep square bars, add
            ``"borderRadius": 0`` to the series' ``itemStyle``.

            On a time ``xAxis`` or ``yAxis``, the axis tooltip header and axis
            pointer label show a midnight value as a date (for example
            ``2026-08-18``) and any other value as a date and time to the
            second, so an hourly point at midnight shows only its date. An
            ``axisPointer.label.formatter`` replaces this, whether it's set on
            the axis, ``tooltip``, ``grid.tooltip``, the top-level
            ``axisPointer``, a timeline tick, or a ``media`` override.
            ``"{value}"`` restores ECharts' default label. Tooltip values
            show the datetimes of a dataframe source the same way, in the
            browser's local time even with ``"useUTC": True``, so a tooltip
            datetime can differ from its axis label.

        key : str, int, or None
            An optional key that gives this element a stable identity. If this
            is ``None`` (default) and the chart is display-only, identity
            follows its position in the app, so moving it can reset the chart
            and replay its entry animation. If this is ``None`` and selections
            are activated, identity also includes the chart's parameters, so a
            change to the spec, theme, renderer, size, ``selection_default``,
            or ``alt`` resets the selection.

            If selections are activated and ``key`` is provided, Streamlit
            will register the key in Session State to store the selection
            state, and the selection survives changes to your ``spec``,
            ``theme``, and ``renderer``. When the data changes, a brush
            selection updates to the points now inside its region. Streamlit
            then reruns the app (or the chart's fragment) once to report them
            and calls ``on_select`` if it's a callable. The run this starts
            does not rerun again. Data that changes on every run still adds
            one extra rerun each time something else triggers a run, such as
            each ``run_every`` tick of the chart's fragment. Inside a form,
            the update waits for submit.
            Clicked points (``selectedMode``) keep their indices even if
            different rows now sit at those positions, so check them before
            indexing. For more details, see `Widget behavior
            <https://docs.streamlit.io/develop/concepts/architecture/widget-behavior>`_.

            To set or clear the selection from Python, assign a dictionary with
            the same schema to the key in Session State. For more information,
            see ``selection_default`` and Example 5.

            If ``key`` is provided, it will be used as a CSS class name
            prefixed with ``st-key-``, and the chart keeps its identity across
            reruns even when the spec, theme, or renderer changes.

        on_select : "ignore", "rerun", or callable
            How the chart should respond to user selection events. This
            controls whether or not the chart behaves like an input widget.
            ``on_select`` can be one of the following:

            - ``"ignore"`` (default): Streamlit will not react to any selection
              events in the chart. The chart will not behave like an input
              widget.

            - ``"rerun"``: Streamlit will rerun the app when the user selects
              data in the chart. In this case, ``st.echarts_chart`` will return
              the selection data as a dictionary.

            - A ``callable``: Streamlit will rerun the app and execute the
              ``callable`` as a callback function before the rest of the app.
              In this case, ``st.echarts_chart`` will return the selection data
              as a dictionary.

            When ``on_select`` is not ``"ignore"``, Streamlit returns whatever
            selections you enable in your ``spec``. Enable point selection by
            setting ``selectedMode`` on a series (for example,
            ``{"type": "bar", "selectedMode": "multiple", "data": [...]}``), and
            enable region selection by adding a
            `brush <https://echarts.apache.org/en/option.html#brush>`_ component
            or ``toolbox.feature.brush``. Target an axis on the brush (for
            example, ``"brush": {"xAxisIndex": "all"}``) so its regions are
            reported in ``areas`` and survive resizes. A brush without an
            axis, grid, or geo target only has pixel geometry, so its regions
            are omitted from ``areas`` and dropped when the chart resizes.

            In a heatmap or a scatter plot on a category axis, a click selects
            every item in that category, for example a whole column of a
            heatmap, because ECharts selects points by item name and names
            category-axis items after their category. To select single items,
            add a column with a unique name per row and point
            ``encode.itemName`` at it. If the chart has a ``visualMap``, also
            set ``visualMap.dimension`` to your value column, since a
            ``visualMap`` maps the last column by default.

            Selected data is grouped by series in ``EChartsState.selection.selected``,
            and brush geometry is returned in ``EChartsState.selection.areas``.
            Selections are re-applied visually after reruns. Double-click the
            chart to clear both point and brush selections. If your ``spec``
            enables neither, the chart still renders but never returns a
            selection, and Streamlit logs a warning.

        selection_default : dict or None
            The initial selection when the chart has no stored selection. A
            selection you assign to ``st.session_state[key]`` before the chart
            renders takes precedence. This uses the schema that the chart
            returns, for example:
            ``{"selection": {"selected": [{"series_index": 0, "data_indices": [2]}]}}``.
            If this is ``None`` (default), Streamlit doesn't set an initial
            selection. ``selection_default`` can't be used with
            ``on_select="ignore"``. Changing ``selection_default`` does not
            replace the current selection on a keyed chart. In a form with
            ``clear_on_submit=True``, the chart returns to this default, or
            clears the selection if no default was provided.

            - ``selected`` entries need ``series_index`` and ``data_indices``,
              and a series that sets ``selectedMode``. Add ``data_type`` to
              select the edges of a graph, sankey, or chord series.
            - ``areas`` entries need ``brush_type``, ``coord_range``, and a
              ``brush`` that targets exactly one Cartesian grid.
              ``brush_index`` defaults to ``0``. On a category axis,
              ``coord_range`` contains 0-based positions. For example,
              ``[1, 2]`` covers the second and third categories.

            A selection set from Python doesn't call an ``on_select`` callback.
            Streamlit ignores entries that don't fit the chart and, when it can
            tell from ``spec``, logs a warning.

            Setting a selection from Python has the following limitations:

            - If a ``brush`` covers several grids, such as a price chart above
              a volume chart, its areas can't be set because they don't record
              their grid. The same applies to a ``brush`` without an axis or
              grid target.
            - Only the browser knows which items an area covers. The run that
              sets an area returns the validated selection without computing
              which items the area covers. If the browser adjusts the
              selection, for example to report which items a brush covers,
              Streamlit reruns the app, or the fragment whose run set
              the selection, at most once after the current run finishes.
              Inside a form, the browser sends the adjustment on submit. To
              filter data right away, use ``coord_range``.
            - If you set an area on every run, your app never receives the
              items it covers. Set areas in a callback instead.
            - To update a chart in a different ``st.fragment``, trigger a
              full-app rerun (``st.rerun()``) so the target chart renders in
              the same run that applies the assignment.
            - On a category axis, ECharts rounds ``coord_range`` to whole
              positions, so an area starts and ends at the center of a
              category. If a category has several bars side by side, the area
              can miss some of them, even if you set an area that the chart
              returned.
            - Items that the chart doesn't show, such as rows outside a zoom
              window or in a series hidden through the legend, can't be
              selected.
            - Clearing the selection doesn't deselect items that set
              ``"selected": True`` in your ``spec``.

        renderer : "canvas" or "svg"
            The renderer passed to ECharts. This can be one of the following:

            - ``"canvas"`` (default): Best for large datasets.
            - ``"svg"``: Produces real DOM nodes that are better for printing,
              sharp scaling, and accessibility.

        alt : str or None
            A description of the chart for screen readers and other assistive
            technologies. Streamlit maps this to ECharts'
            ``aria.label.description``, which becomes the chart's accessible
            name. If this is ``None`` (default), ECharts keeps its generated
            data-derived name when ``aria.enabled`` is on.

            An empty or whitespace-only string is treated the same as ``None``
            and is logged so authors notice the dual meaning of ``alt=""``
            across commands (decorative only on ``st.image`` / ``st.pyplot``).

            When both ``alt`` and an author ``aria.label.description`` are set,
            ``alt`` overrides that description for the accessible name. A
            non-empty ``alt`` also keeps the chart named even if the option
            sets ``aria.enabled`` to ``False``. Because ECharts already generates
            a data-derived name, prefer a short, specific description; a vague
            one can be worse than none. This is a short description of the
            chart, not a full text alternative for dense graphics.

        Returns
        -------
        element or EChartsState
            If ``on_select`` is ``"ignore"`` (default), this command returns an
            internal placeholder for the chart element. Otherwise, this command
            returns an ``EChartsState`` object. This object is dictionary-like
            and supports both key and attribute notation. To use this type in
            an annotation, import it from ``streamlit.typing``.

        Examples
        --------
        **Example 1: Basic bar chart**

        .. code-block:: python
           :filename: streamlit_app.py

           import streamlit as st

           st.echarts_chart(
               {
                   "xAxis": {"type": "category", "data": ["A", "B", "C", "D", "E"]},
                   "yAxis": {"type": "value"},
                   "series": [{"type": "bar", "data": [5, 20, 36, 10, 10]}],
               },
               alt="Bar chart of categories A through E",
           )

        .. output::
           https://doc-echarts-chart.streamlit.app/
           height: 400px

        **Example 2: Chart from a dataframe**

        Pass a dataframe as ``dataset.source``. Streamlit preserves its column
        order through ``dataset.dimensions``, so ECharts maps the first column
        to the category axis and each remaining column to a series. Hover the
        chart and choose **Show data** to view the dataframe in a table.

        .. code-block:: python
           :filename: streamlit_app.py

           import pandas as pd
           import streamlit as st

           df = pd.DataFrame(
               {
                   "product": ["Matcha", "Milk Tea", "Cocoa"],
                   "2015": [43.3, 83.1, 86.4],
                   "2016": [85.8, 73.4, 65.2],
               }
           )

           st.echarts_chart(
               {
                   "legend": {},
                   "tooltip": {},
                   "dataset": {"source": df},
                   "xAxis": {"type": "category"},
                   "yAxis": {},
                   "series": [{"type": "bar"}, {"type": "bar"}],
               }
           )

        **Example 3: Zoom slider, toolbox, and legend**

        In-chart controls such as ``dataZoom`` and ``toolbox`` are configured
        in the spec. ECharts' ``toolbox`` is separate from Streamlit's hover
        toolbar (Show data, download, and fullscreen), so set ``toolbox.left``
        to keep the two from stacking in the top-right corner, and omit
        ``saveAsImage`` if Streamlit's download is enough. Place ``legend`` at
        the top so it doesn't share the footer with a bottom ``dataZoom``
        slider. Each series takes its legend name from its dataframe column.

        With an inside ``dataZoom`` or wheel ``roam`` (on by default for
        treemaps), the wheel scrolls the page until the pointer rests on the
        chart, then zooms or pans. A pinch, or the ``dataZoom`` modifier set in
        ``zoomOnMouseWheel`` or ``moveOnMouseWheel``, acts on the first wheel
        of a new flick, unless that flick started as a page scroll.

        .. code-block:: python
           :filename: streamlit_app.py

           import pandas as pd
           import streamlit as st

           df = pd.DataFrame(
               {
                   "quarter": ["Q1", "Q2", "Q3", "Q4"],
                   "Revenue": [820, 932, 901, 934],
                   "Cost": [500, 610, 550, 700],
               }
           )

           st.echarts_chart(
               {
                   "legend": {"top": 28},
                   "tooltip": {"trigger": "axis"},
                   "toolbox": {
                       "left": 0,
                       "feature": {
                           "magicType": {"type": ["line", "bar"]},
                           "restore": {},
                       },
                   },
                   "dataZoom": [{"type": "inside"}, {"type": "slider"}],
                   "dataset": {"source": df},
                   "xAxis": {"type": "category"},
                   "yAxis": {"type": "value"},
                   "series": [{"type": "line"}, {"type": "bar"}],
               }
           )

        .. output::
           https://doc-echarts-chart-controls.streamlit.app/
           height: 450px

        **Example 4: Point selections driving the app**

        Set ``on_select="rerun"`` to make the chart behave like an input widget,
        and enable point selection in your ``spec`` by setting
        ``selectedMode`` on the series. Streamlit returns selected indices grouped
        by series and data type. For a dataset without transforms, the indices
        address the dataframe's rows.

        .. code-block:: python
           :filename: streamlit_app.py

           import pandas as pd
           import streamlit as st

           df = pd.DataFrame(
               {
                   "day": ["Mon", "Tue", "Wed", "Thu", "Fri"],
                   "sales": [120, 200, 150, 80, 70],
               }
           )

           event = st.echarts_chart(
               {
                   "dataset": {"source": df},
                   "xAxis": {"type": "category"},
                   "yAxis": {"type": "value"},
                   "series": [{"type": "bar", "selectedMode": "multiple"}],
               },
               key="sales",
               on_select="rerun",
           )

           rows = [
               i for group in event.selection.selected for i in group["data_indices"]
           ]
           st.dataframe(df.iloc[rows])

        .. output::
           https://doc-echarts-chart-selection.streamlit.app/
           height: 500px

        **Example 5: Set and clear a selection from Python**

        Assign a selection to the chart's key in Session State to change what is
        selected. Set it in a callback or before the chart command runs. Use
        ``selection_default`` to start with a selection.

        .. code-block:: python
           :filename: streamlit_app.py

           import streamlit as st


           def select_days(indices):
               st.session_state.visits = {
                   "selection": {
                       "selected": [{"series_index": 0, "data_indices": indices}]
                   }
               }


           with st.container(horizontal=True):
               st.button("Weekend", on_click=select_days, args=([5, 6],))
               st.button("Clear", on_click=select_days, args=([],))

           event = st.echarts_chart(
               {
                   "xAxis": {
                       "type": "category",
                       "data": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
                   },
                   "yAxis": {"type": "value"},
                   "series": [
                       {
                           "type": "bar",
                           "selectedMode": "multiple",
                           "data": [12, 18, 9, 14, 21, 30, 27],
                       }
                   ],
               },
               key="visits",
               on_select="rerun",
               selection_default={
                   "selection": {"selected": [{"series_index": 0, "data_indices": [0]}]}
               },
           )

           event.selection.selected

        .. output::
           https://doc-echarts-chart-set-selection.streamlit.app/
           height: 600px

        """
        validate_width(width, allow_content=True)
        validate_height(height, allow_content=True)

        if theme not in {"streamlit", None}:
            raise StreamlitValueError("theme", ["'streamlit'", "None"])

        if renderer not in {"canvas", "svg"}:
            raise StreamlitValueError("renderer", ["'canvas'", "'svg'"])

        on_select_callback = validate_on_change_mode(
            on_select,
            supported_modes=("rerun", "ignore"),
            none_supported=False,
            param_name="on_select",
        )

        key = to_key(key)
        is_selection_activated = on_select != "ignore"

        if selection_default is not None and not is_selection_activated:
            raise StreamlitIncompatibleParametersError(
                "selection_default",
                "on_select='ignore'",
                explanation=(
                    "Set `on_select` to `'rerun'` or a callback to use "
                    "`selection_default`."
                ),
            )

        if is_selection_activated:
            # Run some checks that are only relevant when selections are activated
            is_callback = on_select_callback is not None
            check_widget_policies(
                self.dg,
                key,
                on_change=on_select_callback,
                default_value=None,
                writes_allowed=True,
                enable_check_callback_rules=is_callback,
            )

        normalized_option, arrow_datasets = _normalize_spec(spec)
        normalized_alt = normalize_alt(alt)

        # Only walk option variants when alt is present; the common path skips it.
        existing_description = (
            _author_aria_label_description(normalized_option)
            if normalized_alt is not None
            else None
        )
        # Authors can also set this on the option; log so they see that alt wins.
        if existing_description:
            _LOGGER.warning(
                "The ECharts option already sets aria.label.description=%r. "
                "The alt=%r parameter overrides it for the accessible name.",
                existing_description,
                normalized_alt,
                stack_info=True,
            )

        if is_selection_activated and not _enables_selection(normalized_option):
            # The chart still renders, but it can never return a selection, and
            # a chart that silently swallows clicks is hard to debug from the
            # app alone.
            _LOGGER.warning(
                "`st.echarts_chart` has selections activated through `on_select`, "
                "but the provided spec doesn't enable any: no series sets "
                "`selectedMode`, there is no `brush` component, and no "
                "`toolbox.feature.brush`. The chart will render, but it will never "
                "return a selection.",
                stack_info=True,
            )

        echarts_chart_proto = EChartsChartProto()
        echarts_chart_proto.spec = _serialize_option(normalized_option)
        echarts_chart_proto.theme = theme or ""
        echarts_chart_proto.renderer = (
            EChartsChartProto.Renderer.SVG
            if renderer == "svg"
            else EChartsChartProto.Renderer.CANVAS
        )
        if normalized_alt is not None:
            # Carry alt on its own proto field so it is not baked into the
            # wire spec JSON (applied on the frontend as aria.label.description).
            echarts_chart_proto.alt = normalized_alt

        # The spec references each dataset by name; the frontend swaps the
        # rows back in before rendering.
        for name, data_bytes in arrow_datasets.items():
            dataset_proto = echarts_chart_proto.datasets.add()
            dataset_proto.name = name
            dataset_proto.has_name = True
            dataset_proto.data.data = data_bytes

        # The backend only resolves the "content" default; the frontend handles
        # the actual layout.
        final_width = _resolve_content_width(width, spec)
        final_height = _resolve_content_height(height, spec)

        ctx = get_script_run_ctx()

        echarts_chart_proto.selection_activated = is_selection_activated
        if is_selection_activated:
            # Selections are activated, treat the ECharts chart as a widget.
            echarts_chart_proto.form_id = current_form_id(self.dg)

        selection_default_json: str | None = None
        if selection_default is not None:
            selection_default_json = json.dumps(
                _validate_selection_state(selection_default, normalized_option)
            )
            echarts_chart_proto.selection_default = selection_default_json

        # An element ID is computed for selection widgets and for any chart the
        # user gave a key. The key case is not only cosmetic: the frontend
        # derives the ``st-key-<key>`` CSS class from the ID and uses the ID as
        # a stable identity across reruns, which keeps ECharts from remounting
        # and replaying its entry animation. Unkeyed display-only charts skip
        # the ID entirely so they stay off the widget path.
        if is_selection_activated or key is not None:
            echarts_chart_proto.id = compute_and_register_element_id(
                "echarts_chart",
                user_key=key,
                # Identity rules:
                # - Keyed display-only: key only, so data/theme/renderer
                #   changes keep the instance.
                # - Keyed widget: key + is_selection_activated, so toggling
                #   on_select gets a fresh ID and drops stale frontend
                #   selection state.
                # - Unkeyed widget: all params, so any spec/theme/renderer/size
                #   change resets the selection. The spec carries each Arrow
                #   dataset's content hash, so a data change counts too.
                key_as_main_identity=(
                    {"is_selection_activated"} if is_selection_activated else True
                ),
                dg=self.dg if is_selection_activated else None,
                spec=echarts_chart_proto.spec,
                theme=theme,
                renderer=renderer,
                width=width,
                height=height,
                is_selection_activated=is_selection_activated,
                selection_default=selection_default_json,
                alt=normalized_alt,
            )

        layout_config = LayoutConfig(width=final_width, height=final_height)
        # A display-only chart has an element ID only when the author set a key.
        # An active selection is reported, not settable through this API.
        agent_props = agent_spec.element(
            "echarts_chart",
            key=echarts_chart_proto.id or None,
            support="action_unsupported" if is_selection_activated else None,
            # Reported only with selections on; the documented default,
            # "ignore", is left out. A callback reaches the server too, so
            # it is "rerun".
            on_select="rerun" if is_selection_activated else None,
            alt=echarts_chart_proto.alt or None,
            data_builder=lambda: _echarts_data(
                echarts_chart_proto, coordinates=self.dg._get_write_delta_path_str()
            ),
        )

        if not is_selection_activated:
            return self.dg._enqueue(
                "echarts_chart",
                echarts_chart_proto,
                layout_config=layout_config,
                agent_props=agent_props,
            )

        serde = EChartsChartSelectionSerde(selection_default=selection_default_json)

        def call_on_select() -> None:
            # A hit report lists the items under areas that Python set, so it is
            # not a user selection. Streamlit deserializes the incoming value,
            # which sets ``serde.is_hit_report``, right before it runs widget
            # callbacks.
            if on_select_callback is not None and not serde.is_hit_report:
                on_select_callback()

        widget_state = register_widget(
            echarts_chart_proto.id,
            on_change_handler=call_on_select
            if on_select_callback is not None
            else None,
            deserializer=serde.deserialize,
            serializer=serde.serialize,
            ctx=ctx,
            value_type="string_value",
        )
        selection_state = widget_state.value
        # Send the selection to the browser when Python assigned it in this run
        # (``value_changed``) or in an earlier run that did not render the chart.
        # In the earlier-run case, Session State holds either the raw assigned
        # dict or a non-default ``EChartsState`` while the browser sends no value.
        must_apply_selection = (
            widget_state.value_changed
            or not isinstance(selection_state, EChartsState)
            or (
                widget_state.incoming_serialized_value is None
                and selection_state != serde.deserialize(None)
            )
        )
        if must_apply_selection:
            selection_state_json = json.dumps(
                _validate_selection_state(selection_state, normalized_option)
            )
            echarts_chart_proto.selection_state = selection_state_json
            selection_state = serde.deserialize(selection_state_json)
            if key is not None:
                # Store the validated selection under the key so the browser
                # echoing it on the next run doesn't count as a change and call
                # ``on_select``. Store a separate copy so mutations to the
                # returned value can't reach Session State.
                get_session_state().reset_state_value(
                    key, serde.deserialize(selection_state_json)
                )
        self.dg._enqueue(
            "echarts_chart",
            echarts_chart_proto,
            layout_config=layout_config,
            has_one_shot_effect=must_apply_selection,
            agent_props=agent_props,
        )
        return selection_state

    @property
    def dg(self) -> DeltaGenerator:
        """The associated DeltaGenerator."""
        return cast("DeltaGenerator", self)
