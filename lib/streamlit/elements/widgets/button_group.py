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

from collections import Counter
from collections.abc import Callable, Sequence
from functools import cached_property
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    Literal,
    TypeAlias,
    TypeVar,
    cast,
    overload,
)

from streamlit.dataframe_util import convert_anything_to_list
from streamlit.elements.lib import agent_spec, browser_text
from streamlit.elements.lib.form_utils import current_form_id, is_in_form
from streamlit.elements.lib.layout_utils import (
    ButtonLikeSize,
    Width,
    create_layout_config,
    get_button_like_size_proto,
)
from streamlit.elements.lib.options_selector_utils import (
    convert_to_sequence_and_check_comparable,
    get_default_indices,
    maybe_coerce_enum,
    maybe_coerce_enum_sequence,
    validate_and_sync_multiselect_value_with_options,
    validate_and_sync_value_with_options,
)
from streamlit.elements.lib.policies import (
    check_widget_policies,
    maybe_raise_label_warnings,
    validate_label_visibility,
)
from streamlit.elements.lib.utils import (
    Key,
    LabelVisibility,
    compute_and_register_element_id,
    get_label_visibility_proto_value,
    save_for_app_testing,
    to_key,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitIncompatibleParametersError,
    StreamlitValueError,
)
from streamlit.proto.ButtonGroup_pb2 import ButtonGroup as ButtonGroupProto
from streamlit.proto.ButtonLikeSize_pb2 import ButtonLikeSize as ButtonLikeSizeProto
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx
from streamlit.runtime.state import (
    BindOption,
    OnChangeMode,
    PersistStateOption,
    get_session_state,
    register_widget,
    validate_on_change_mode,
    widget_checks,
)
from streamlit.string_util import extract_leading_icon, to_help_str

if TYPE_CHECKING:
    from streamlit.dataframe_util import OptionSequence
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.runtime.state import (
        WidgetArgs,
        WidgetCallback,
        WidgetKwargs,
    )
    from streamlit.runtime.state.common import (
        RegisterWidgetResult,
        WidgetDeserializer,
        WidgetSerializer,
        WidgetValidator,
    )
    from streamlit.runtime.state.widget_checks import Violation

T = TypeVar("T")
V = TypeVar("V")

SelectionMode: TypeAlias = Literal["single", "multi"]


def _split_leading_icon(label: str) -> tuple[str, str]:
    """Split a leading icon, which the frontend shows separately, from a label.

    The icon is extracted only if it's followed by a space or is the entire
    label (icon-only). Without one, the icon is empty and the rest is the label.
    """
    parts = label.split(" ", 1)
    icon, remaining = extract_leading_icon(parts[0].strip())
    if icon and not remaining:
        return icon, parts[1] if len(parts) > 1 else ""
    return "", label


def _browser_label(label: str) -> str:
    """The label the browser sends for an option whose ``format_func`` returns ``label``.

    The frontend joins an extracted icon and the rest with a space and trims
    the result, so ``"🔥 Fire "`` arrives as ``"🔥 Fire"``. A label without an
    icon arrives as it is.
    """
    first = label.split(" ", 1)[0]
    if (
        first == first.strip()
        and not first.endswith(("_", "-"))
        and browser_text.browser_trim(label) == label
    ):
        # Rebuilding the label around its first space changes nothing, so the
        # icon lookup, which is slow for emoji, is skipped. An icon extraction
        # drops a `_` or `-` after the icon, so "🔥- Hot" arrives as "🔥 Hot".
        return label
    icon, rest = _split_leading_icon(label)
    if not icon:
        return label
    return browser_text.browser_trim(f"{icon} {rest}")


class _SingleSelectButtonGroupSerde(Generic[T]):
    """String-based serde for single-select ButtonGroup widgets.

    Uses string-based values (formatted option strings) for robust handling
    of dynamic option changes.
    """

    options: Sequence[T]
    formatted_options: list[str]
    formatted_option_to_option_index: dict[str, int]
    default_option_index: int | None
    format_func: Callable[[Any], str]
    session_state_fallback: T | None
    required: bool
    in_form: bool

    def __init__(
        self,
        options: Sequence[T],
        *,
        formatted_options: list[str],
        formatted_option_to_option_index: dict[str, int],
        default_option_index: int | None = None,
        format_func: Callable[[Any], str] = str,
        session_state_fallback: T | None = None,
        required: bool = False,
        in_form: bool = False,
    ) -> None:
        self.options = options
        self.formatted_options = formatted_options
        self.formatted_option_to_option_index = formatted_option_to_option_index
        self.default_option_index = default_option_index
        self.format_func = format_func
        self.session_state_fallback = session_state_fallback
        self.required = required
        self.in_form = in_form

    @cached_property
    def _label_counts(self) -> Counter[str]:
        # Built on the first check, so a widget whose value never changes pays
        # nothing for it.
        return Counter(self.formatted_options)

    def validate(
        self, ui_value: Sequence[str] | None, **_kwargs: Any
    ) -> Violation | None:
        """Refuse a label a client was not shown, more than one, or none.

        A required widget is never cleared, except back to an empty default
        inside a form.
        """
        if ui_value:
            return widget_checks.items_of(self._label_counts, ui_value, max_items=1)
        # No selection. An unset value reads as the default, and `[]` is a
        # deselection, whatever the default.
        if ui_value is None and self.default_option_index is not None:
            return None
        if self.in_form and self.default_option_index is None:
            # A form that clears on submit restores the empty default, and the
            # browser submits the form while this widget is empty.
            return None
        return widget_checks.filled(None, required=self.required)

    def serialize(self, v: T | str | None) -> list[str]:
        """Serialize single-select value to a list of strings for wire format."""
        if v is None:
            return []
        if len(self.options) == 0:
            return []

        # First, try to find the option by value in the options list
        for index, opt in enumerate(self.options):
            if opt == v:
                return [self.formatted_options[index]]

        # If not found by direct comparison, try by formatted string
        try:
            formatted_value = self.format_func(v)
        except Exception:
            return [str(v)]

        return [formatted_value]

    def deserialize(self, ui_value: list[str] | None) -> T | str | None:
        """Deserialize from a list of strings to a single value."""
        if len(self.options) == 0:
            return None

        # None means initial state - use default if available
        if ui_value is None:
            if self.default_option_index is not None:
                return self.options[self.default_option_index]
            return None

        # Empty list means explicit deselection by user - return None
        if len(ui_value) == 0:
            return None

        string_value = ui_value[0]

        # Look up the option index by formatted string
        option_index = self.formatted_option_to_option_index.get(string_value)
        if option_index is not None:
            return self.options[option_index]

        # Value not found in the current options mapping. This happens when options
        # or format_func changes dynamically (e.g. a language switch): the frontend
        # sends a stale wire value from the previous mapping that can't be resolved.
        # Prefer the last known session-state value (the user's live selection) over
        # the configured default so the boundary check does not detect a spurious
        # difference and fire an on_change callback. The session-state value is
        # always more accurate than the default because it reflects what the user
        # actually had selected (e.g. user clicked "B" while default was "A").
        if self.session_state_fallback is not None:
            return self.session_state_fallback
        # Any other unknown label passes through as the label, so it never reads
        # as the stored value: validate refuses it.
        return string_value


class _MultiSelectButtonGroupSerde(Generic[T]):
    """String-based serde for multi-select ButtonGroup widgets.

    Uses string-based values (formatted option strings) for robust handling
    of dynamic option changes.
    """

    options: Sequence[T]
    formatted_options: list[str]
    formatted_option_to_option_index: dict[str, int]
    default_option_indices: list[int]
    format_func: Callable[[Any], str]
    session_state_fallback: list[T] | None

    def __init__(
        self,
        options: Sequence[T],
        *,
        formatted_options: list[str],
        formatted_option_to_option_index: dict[str, int],
        default_option_indices: list[int] | None = None,
        format_func: Callable[[Any], str] = str,
        session_state_fallback: list[T] | None = None,
    ) -> None:
        self.options = options
        self.formatted_options = formatted_options
        self.formatted_option_to_option_index = formatted_option_to_option_index
        self.default_option_indices = default_option_indices or []
        self.format_func = format_func
        self.session_state_fallback = session_state_fallback

    @cached_property
    def _label_counts(self) -> Counter[str]:
        # Built on the first check, so a widget whose value never changes pays
        # nothing for it.
        return Counter(self.formatted_options)

    @cached_property
    def _default_repeats(self) -> Counter[str] | None:
        # Built on the first check, like the label counts.
        return widget_checks.repeats(
            self.formatted_options[i] for i in self.default_option_indices
        )

    def validate(
        self, ui_value: Sequence[str] | None, **_kwargs: Any
    ) -> Violation | None:
        """Refuse labels a client was not shown, or a repeated one.

        A label may repeat as often as the default repeats it, such as
        ``default=["a", "a"]``, because a form that clears on submit sends
        that default back. A toggle in the browser never repeats one.
        """
        if ui_value is None:
            return None
        return widget_checks.items_of(
            self._label_counts, ui_value, held=self._default_repeats
        )

    def serialize(self, value: list[T | str] | list[T] | None) -> list[str]:
        """Serialize multi-select values to list of strings for wire format."""
        if value is None:
            return []
        converted_value = convert_anything_to_list(value)
        values: list[str] = []
        for v in converted_value:
            # First, try to find the option by value in the options list
            found = False
            for index, opt in enumerate(self.options):
                if opt == v:
                    values.append(self.formatted_options[index])
                    found = True
                    break

            if found:
                continue

            # If not found by direct comparison, try by formatted string
            try:
                formatted_value = self.format_func(v)
            except Exception:
                values.append(str(v))
                continue

            values.append(formatted_value)
        return values

    def deserialize(self, ui_value: list[str] | None) -> list[T | str] | list[T]:
        """Deserialize from list of strings to list of values."""
        if ui_value is None:
            return [self.options[i] for i in self.default_option_indices]

        # The resolved options, and the value with each unknown label kept as
        # the label. An unknown label can be a stale wire value from a previous
        # format_func mapping (e.g. a language switch).
        values: list[T] = []
        with_unknown: list[T | str] = []
        for v in ui_value:
            option_index = self.formatted_option_to_option_index.get(v)
            if option_index is not None:
                values.append(self.options[option_index])
                with_unknown.append(self.options[option_index])
            else:
                with_unknown.append(v)

        # A label change never changes the selection, so recover stale wire entries
        # from the last known session-state selection: that keeps the boundary
        # check from firing a spurious on_change and stops a relabeled selection from
        # being truncated. Each unresolvable wire entry is a stale label for one
        # previously selected option that is not already resolved (a "candidate"),
        # so comparing counts tells us whether a deselect also happened this rerun:
        #   - stale_count >= len(candidates): labels only. Recover every candidate
        #     and keep any newly resolved additions.
        #   - stale_count <  len(candidates): at least one option was deselected.
        #     Stale labels are opaque, so keep only the resolved survivors rather
        #     than risk restoring the option the user just removed (a still-selected
        #     option relabeled in the same rerun is dropped; this is rare).
        # With no session-state fallback, an unknown label passes through as the
        # label, so it never reads as the stored value: validate refuses it.
        dropped_stale = len(values) < len(ui_value)
        if dropped_stale and self.session_state_fallback is not None:
            candidates = [o for o in self.session_state_fallback if o not in values]
            stale_count = len(ui_value) - len(values)
            if stale_count >= len(candidates):
                additions = [o for o in values if o not in self.session_state_fallback]
                return list(self.session_state_fallback) + additions
            return values
        return with_unknown


def _build_proto(
    widget_id: str,
    formatted_options: Sequence[ButtonGroupProto.Option],
    default_values: list[int],
    disabled: bool,
    current_form_id: str,
    click_mode: ButtonGroupProto.ClickMode.ValueType,
    style: Literal["pills", "segmented_control"] = "pills",
    label: str | None = None,
    label_visibility: LabelVisibility = "visible",
    help: str | None = None,
    required: bool = False,
    wrap: bool | None = None,
    size: ButtonLikeSizeProto.ValueType = (
        ButtonLikeSizeProto.BUTTON_LIKE_SIZE_UNSPECIFIED
    ),
) -> ButtonGroupProto:
    proto = ButtonGroupProto()

    proto.id = widget_id
    proto.default[:] = default_values
    proto.form_id = current_form_id
    proto.disabled = disabled
    proto.click_mode = click_mode
    proto.style = ButtonGroupProto.Style.Value(style.upper())
    proto.required = required

    # not passing the label looks the same as a collapsed label
    if label is not None:
        proto.label = label
        proto.label_visibility.value = get_label_visibility_proto_value(
            label_visibility
        )
        if help is not None:
            proto.help = to_help_str(help)

    # Leave wrap and size out of the element ID: they only change layout, so
    # changing them must not reset the widget's value.
    if wrap is not None:
        proto.wrap = wrap
    proto.size = size

    for formatted_option in formatted_options:
        proto.options.append(formatted_option)
    return proto


def _maybe_raise_selection_mode_warning(selection_mode: SelectionMode) -> None:
    """Check if the selection_mode value is valid or raise exception otherwise."""
    if selection_mode not in {"single", "multi"}:
        raise StreamlitValueError("selection_mode", ["'single'", "'multi'"])


class ButtonGroupMixin:
    # pills overloads:
    # 1. required=True with default set -> guaranteed V return
    @overload
    def pills(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["single"] = "single",
        default: V,
        required: Literal[True],
        format_func: Callable[[Any], str] | None = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> V: ...
    # 2. required=True without default -> V | None
    @overload
    def pills(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["single"] = "single",
        default: None = None,
        required: Literal[True],
        format_func: Callable[[Any], str] | None = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> V | None: ...
    # 3. Single-select with required=False or a non-literal bool -> V | None
    @overload
    def pills(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["single"] = "single",
        default: V | None = None,
        required: bool = False,
        format_func: Callable[[Any], str] | None = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> V | None: ...
    # 4. Multi-select with a sequence default -> list[V]
    # Split from overload 5 so checkers solve V from options, not from default:
    # a combined `default: Sequence[V] | V | None` makes `default=[1]` solve V
    # as `int | Sequence[int]` and yields `list[V | Sequence[V]]`.
    # Include None so a `list[V] | None` default matches this overload without
    # relying on checker union expansion.
    # Reject required=True in multi-select mode statically: it raises
    # StreamlitAPIException at runtime. Keep Literal[False] rather than bool --
    # bool cannot exclude True, so a `required: bool` variable then matches no
    # overload here, even when its value is False.
    @overload
    def pills(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["multi"],
        default: Sequence[V] | None,
        required: Literal[False] = False,
        format_func: Callable[[Any], str] | None = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> list[V]: ...
    # 5. Multi-select with a scalar default or None -> list[V]
    @overload
    def pills(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["multi"],
        default: V | None = None,
        required: Literal[False] = False,
        format_func: Callable[[Any], str] | None = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> list[V]: ...
    @gather_metrics("pills")
    def pills(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["single", "multi"] = "single",
        default: Sequence[V] | V | None = None,
        required: bool = False,
        format_func: Callable[[Any], str] | None = None,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> list[V] | V | None:
        r"""Display a pills widget.

        A pills widget is similar to a ``st.selectbox`` or ``st.multiselect``
        where the ``options`` are displayed as pill-buttons instead of a
        drop-down list.

        Parameters
        ----------
        label : str
            A short label explaining to the user what this widget is for.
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

        options : Iterable of V
            Labels for the select options in an ``Iterable``. This can be a
            ``list``, ``set``, or anything supported by ``st.dataframe``. If
            ``options`` is dataframe-like, the first column will be used. Each
            label will be cast to ``str`` internally by default and can
            optionally contain GitHub-flavored Markdown, including the Markdown
            directives described in the ``body`` parameter of ``st.markdown``.

        selection_mode : "single" or "multi"
            The selection mode for the widget. If this is ``"single"``
            (default), only one option can be selected. If this is ``"multi"``,
            multiple options can be selected.

        default : Iterable of V, V, or None
            The value of the widget when it first renders. If the
            ``selection_mode`` is ``multi``, this can be a list of values, a
            single value, or ``None``. If the ``selection_mode`` is
            ``"single"``, this can be a single value or ``None``.

        required : bool
            Whether a selection is required. If this is ``True`` and
            ``selection_mode="single"``, users cannot deselect an option once
            one is selected. Clicking an already-selected option does nothing.
            The default is ``False``.

            If ``required=True`` is used with ``selection_mode="multi"``, an
            exception is raised.

            .. note::
               Outside a form, Streamlit refuses a change that clears a
               required selection, even from a modified client. Inside a
               form, a widget without a default can return to no selection,
               as when a form with ``clear_on_submit=True`` clears it. A
               widget that starts without a selection returns ``None`` until
               the user picks an option.

        format_func : function
            Function to modify the display of the options. It receives
            the raw option as an argument and should output the label to be
            shown for that option. This has no impact on the return value of
            the command. The output can optionally contain GitHub-flavored
            Markdown, including the Markdown directives described in the
            ``body`` parameter of ``st.markdown``.

        key : str, int, or None
            An optional string or integer to use as the unique key for
            the widget. If this is ``None`` (default), a key will be
            generated for the widget based on the values of the other
            parameters. No two widgets may have the same key. Assigning
            a key stabilizes the widget's identity and preserves its
            state across reruns even when other parameters change.

            .. note::
               Changing ``selection_mode`` resets the widget even when a
               key is provided.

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
            How the pills widget should respond to value changes. This controls
            whether or not Streamlit reruns the app when the user interacts
            with the pills. ``on_change`` can be one of the following:

            - ``"rerun"`` (default): Streamlit reruns the app when the user
              selects, replaces, or clears a pill. Clearing is unavailable
              when ``required=True`` in single-select mode. In multi-select
              mode, adding or removing a pill also reruns. Keyboard
              activation commits the same way as a click.

            - ``"ignore"``: Streamlit will not rerun the app when the user
              commits a new value. The pills still update in the UI.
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
            An optional boolean that disables the widget if set to ``True``.
            The default is ``False``.

        label_visibility : "visible", "hidden", or "collapsed"
            The visibility of the label. The default is ``"visible"``. If this
            is ``"hidden"``, Streamlit displays an empty spacer instead of the
            label, which can help keep the widget aligned with other widgets.
            If this is ``"collapsed"``, Streamlit displays no label or spacer.

        width : "content", "stretch", or int
            The width of the pills widget. This can be one of the following:

            - ``"content"`` (default): The width of the widget matches the
              width of its content, but doesn't exceed the width of the parent
              container.
            - ``"stretch"``: The width of the widget matches the width of the
              parent container.
            - An integer specifying the width in pixels: The widget has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the widget matches the width
              of the parent container.

        wrap : bool or None
            Whether the options can wrap onto multiple rows. This can be one
            of the following:

            - ``None`` (default): Streamlit decides based on the surrounding
              layout. Inside a horizontal container or when directly placed
              in a column (not nested in another container), the options stay on a single row and scroll
              horizontally if needed; in other layouts, the options wrap onto
              additional rows.
            - ``True``: If the options are too wide for the available space,
              they wrap onto additional rows.
            - ``False``: The options stay on a single row. If they are too
              wide for the available space, the option group scrolls
              horizontally.

        size : "small", "medium", "large", or None
            The height of each option. This can be one of the following:

            - ``None`` (default): The options use the standard height, which
              looks the same as ``"medium"``, or ``"small"`` inside a card's
              ``header_extras``.
            - ``"small"``: 1.5rem, matching checkboxes and toggles.
            - ``"medium"``: 2rem.
            - ``"large"``: 2.5rem, matching buttons, text inputs, and select
              boxes.

            The label font size doesn't change, and a label that is too wide
            for its option is truncated with an ellipsis. ``"small"`` also
            uses less padding, so with ``width="content"`` the options get
            narrower. ``size`` doesn't change what ``width`` means. Use
            ``"small"`` for dense desktop toolbars, because touch screens
            need larger targets.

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

            An empty query parameter (e.g., ``?tags=``) clears the
            widget. Invalid query parameter values are ignored and removed from
            the URL. For ``selection_mode="multi"``, multiple selections use
            repeated parameters (e.g., ``?tags=Red&tags=Blue``) and duplicates
            are deduplicated.

            When ``on_change="ignore"``, Streamlit updates the URL on the
            same commits described above. As with widgets inside a form,
            the URL can show a value that Python hasn't received yet.
            Python receives the new value on the next rerun, so a page load
            or share uses the updated URL value.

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
        list of V, V, or None
            If the ``selection_mode`` is ``multi``, this is a list of selected
            options or an empty list. If the ``selection_mode`` is
            ``"single"``, this is a selected option or ``None``.

            This contains copies of the selected options, not the originals.

        Examples
        --------
        **Example 1: Multi-select pills**

        Display a multi-select pills widget, and show the selection:

        >>> import streamlit as st
        >>>
        >>> options = ["North", "East", "South", "West"]
        >>> selection = st.pills("Directions", options, selection_mode="multi")
        >>> st.markdown(f"Your selected options: {selection}.")

        .. output::
           https://doc-pills-multi.streamlit.app/
           height: 200px

        **Example 2: Single-select pills with icons**

        Display a single-select pills widget with icons:

        >>> import streamlit as st
        >>>
        >>> option_map = {
        ...     0: ":material/add:",
        ...     1: ":material/zoom_in:",
        ...     2: ":material/zoom_out:",
        ...     3: ":material/zoom_out_map:",
        ... }
        >>> selection = st.pills(
        ...     "Tool",
        ...     options=option_map.keys(),
        ...     format_func=lambda option: option_map[option],
        ...     selection_mode="single",
        ... )
        >>> st.write(
        ...     "Your selected option: "
        ...     f"{None if selection is None else option_map[selection]}"
        ... )

        .. output::
           https://doc-pills-single.streamlit.app/
           height: 200px

        """
        return self._internal_button_group(
            options,
            label=label,
            selection_mode=selection_mode,
            default=default,
            required=required,
            format_func=format_func,
            key=key,
            help=help,
            style="pills",
            on_change=on_change,
            args=args,
            kwargs=kwargs,
            disabled=disabled,
            label_visibility=label_visibility,
            width=width,
            wrap=wrap,
            size=size,
            bind=bind,
            persist_state=persist_state,
        )

    # segmented_control overloads:
    # 1. required=True with default set -> guaranteed V return
    @overload
    def segmented_control(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["single"] = "single",
        default: V,
        required: Literal[True],
        format_func: Callable[[Any], str] | None = None,
        key: str | int | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> V: ...
    # 2. required=True without default -> V | None
    @overload
    def segmented_control(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["single"] = "single",
        default: None = None,
        required: Literal[True],
        format_func: Callable[[Any], str] | None = None,
        key: str | int | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> V | None: ...
    # 3. Single-select with required=False or a non-literal bool -> V | None
    @overload
    def segmented_control(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["single"] = "single",
        default: V | None = None,
        required: bool = False,
        format_func: Callable[[Any], str] | None = None,
        key: str | int | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> V | None: ...
    # 4. Multi-select with a sequence default -> list[V]
    # Split from overload 5 so checkers solve V from options, not from default:
    # a combined `default: Sequence[V] | V | None` makes `default=[1]` solve V
    # as `int | Sequence[int]` and yields `list[V | Sequence[V]]`.
    # Include None so a `list[V] | None` default matches this overload without
    # relying on checker union expansion.
    # Reject required=True in multi-select mode statically: it raises
    # StreamlitAPIException at runtime. Keep Literal[False] rather than bool --
    # bool cannot exclude True, so a `required: bool` variable then matches no
    # overload here, even when its value is False.
    @overload
    def segmented_control(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["multi"],
        default: Sequence[V] | None,
        required: Literal[False] = False,
        format_func: Callable[[Any], str] | None = None,
        key: str | int | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> list[V]: ...
    # 5. Multi-select with a scalar default or None -> list[V]
    @overload
    def segmented_control(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["multi"],
        default: V | None = None,
        required: Literal[False] = False,
        format_func: Callable[[Any], str] | None = None,
        key: str | int | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> list[V]: ...

    @gather_metrics("segmented_control")
    def segmented_control(
        self,
        label: str,
        options: OptionSequence[V],
        *,
        selection_mode: Literal["single", "multi"] = "single",
        default: Sequence[V] | V | None = None,
        required: bool = False,
        format_func: Callable[[Any], str] | None = None,
        key: str | int | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> list[V] | V | None:
        r"""Display a segmented control widget.

        A segmented control widget is a linear set of segments where each of
        the passed ``options`` functions like a toggle button.

        Parameters
        ----------
        label : str
            A short label explaining to the user what this widget is for.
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

        options : Iterable of V
            Labels for the select options in an ``Iterable``. This can be a
            ``list``, ``set``, or anything supported by ``st.dataframe``. If
            ``options`` is dataframe-like, the first column will be used. Each
            label will be cast to ``str`` internally by default and can
            optionally contain GitHub-flavored Markdown, including the Markdown
            directives described in the ``body`` parameter of ``st.markdown``.

        selection_mode : "single" or "multi"
            The selection mode for the widget. If this is ``"single"``
            (default), only one option can be selected. If this is ``"multi"``,
            multiple options can be selected.

        default : Iterable of V, V, or None
            The value of the widget when it first renders. If the
            ``selection_mode`` is ``multi``, this can be a list of values, a
            single value, or ``None``. If the ``selection_mode`` is
            ``"single"``, this can be a single value or ``None``.

        required : bool
            Whether a selection is required. If this is ``True`` and
            ``selection_mode="single"``, users cannot deselect an option once
            one is selected. Clicking an already-selected option does nothing.
            The default is ``False``.

            If ``required=True`` is used with ``selection_mode="multi"``, an
            exception is raised.

            .. note::
               Outside a form, Streamlit refuses a change that clears a
               required selection, even from a modified client. Inside a
               form, a widget without a default can return to no selection,
               as when a form with ``clear_on_submit=True`` clears it. A
               widget that starts without a selection returns ``None`` until
               the user picks an option.

        format_func : function
            Function to modify the display of the options. It receives
            the raw option as an argument and should output the label to be
            shown for that option. This has no impact on the return value of
            the command. The output can optionally contain GitHub-flavored
            Markdown, including the Markdown directives described in the
            ``body`` parameter of ``st.markdown``.

        key : str, int, or None
            An optional string or integer to use as the unique key for
            the widget. If this is ``None`` (default), a key will be
            generated for the widget based on the values of the other
            parameters. No two widgets may have the same key. Assigning
            a key stabilizes the widget's identity and preserves its
            state across reruns even when other parameters change.

            .. note::
               Changing ``selection_mode`` resets the widget even when a
               key is provided.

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
            How the segmented control should respond to value changes. This
            controls whether Streamlit reruns the app when the user interacts
            with the control. ``on_change`` can be one of the following:

            - ``"rerun"`` (default): Streamlit reruns the app when the user
              selects, replaces, or clears a segment. Clearing is unavailable
              when ``required=True`` in single-select mode. In multi-select
              mode, adding or removing a segment also reruns. Keyboard
              activation commits the same way as a click.

            - ``"ignore"``: Streamlit does not rerun the app when the user
              commits a new value. The segmented control still updates in the
              UI. The new value is available on the next rerun triggered by
              something else, such as another widget interaction. Ignored
              commits are held in the browser and are lost if the page is
              refreshed before that rerun, unless ``bind="query-params"``
              is set (see ``bind``). Inside ``st.form``, this has no
              effect: the form already defers all commits until submit.

            - A ``callable``: Streamlit reruns the app and executes the
              ``callable`` as a callback function before the rest of the app.

            - ``None``: This is the same as ``on_change="rerun"``. This value
              exists for backwards compatibility and shouldn't be used.

        args : list or tuple
            An optional list or tuple of args to pass to the callback.

        kwargs : dict
            An optional dict of kwargs to pass to the callback.

        disabled : bool
            An optional boolean that disables the widget if set to ``True``.
            The default is ``False``.

        label_visibility : "visible", "hidden", or "collapsed"
            The visibility of the label. The default is ``"visible"``. If this
            is ``"hidden"``, Streamlit displays an empty spacer instead of the
            label, which can help keep the widget aligned with other widgets.
            If this is ``"collapsed"``, Streamlit displays no label or spacer.

        width : "content", "stretch", or int
            The width of the segmented control widget. This can be one of the
            following:

            - ``"content"`` (default): The width of the widget matches the
              width of its content, but doesn't exceed the width of the parent
              container.
            - ``"stretch"``: The width of the widget matches the width of the
              parent container.
            - An integer specifying the width in pixels: The widget has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the widget matches the width
              of the parent container.

        wrap : bool or None
            Whether the options can wrap onto multiple rows. This can be one
            of the following:

            - ``None`` (default): Streamlit decides based on the surrounding
              layout. Inside a horizontal container or when directly placed
              in a column (not nested in another container), the options stay on a single row and scroll
              horizontally if needed; in other layouts, the options wrap onto
              additional rows.
            - ``True``: If the options are too wide for the available space,
              they wrap onto additional rows.
            - ``False``: The options stay on a single row. If they are too
              wide for the available space, the option group scrolls
              horizontally.

        size : "small", "medium", "large", or None
            The height of each option. This can be one of the following:

            - ``None`` (default): The options use the standard height, which
              looks the same as ``"medium"``, or ``"small"`` inside a card's
              ``header_extras``.
            - ``"small"``: 1.5rem, matching checkboxes and toggles.
            - ``"medium"``: 2rem.
            - ``"large"``: 2.5rem, matching buttons, text inputs, and select
              boxes.

            The label font size doesn't change, and a label that is too wide
            for its option is truncated with an ellipsis. ``"small"`` also
            uses less padding, so with ``width="content"`` the options get
            narrower. ``size`` doesn't change what ``width`` means. Use
            ``"small"`` for dense desktop toolbars, because touch screens
            need larger targets.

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

            An empty query parameter (e.g., ``?tags=``) clears the
            widget. Invalid query parameter values are ignored and removed from
            the URL. For ``selection_mode="multi"``, multiple selections use
            repeated parameters (e.g., ``?tags=Red&tags=Blue``) and duplicates
            are deduplicated.

            When ``on_change="ignore"``, Streamlit updates the URL on the
            same commits described above. As with widgets inside a form,
            the URL can show a value that Python hasn't received yet.
            Python receives the new value on the next rerun, so a page load
            or share uses the updated URL value.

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
        list of V, V, or None
            If the ``selection_mode`` is ``multi``, this is a list of selected
            options or an empty list. If the ``selection_mode`` is
            ``"single"``, this is a selected option or ``None``.

            This contains copies of the selected options, not the originals.

        Examples
        --------
        **Example 1: Multi-select segmented control**

        Display a multi-select segmented control widget, and show the
        selection:

        >>> import streamlit as st
        >>>
        >>> options = ["North", "East", "South", "West"]
        >>> selection = st.segmented_control(
        ...     "Directions", options, selection_mode="multi"
        ... )
        >>> st.markdown(f"Your selected options: {selection}.")

        .. output::
           https://doc-segmented-control-multi.streamlit.app/
           height: 200px

        **Example 2: Single-select segmented control with icons**

        Display a single-select segmented control widget with icons:

        >>> import streamlit as st
        >>>
        >>> option_map = {
        ...     0: ":material/add:",
        ...     1: ":material/zoom_in:",
        ...     2: ":material/zoom_out:",
        ...     3: ":material/zoom_out_map:",
        ... }
        >>> selection = st.segmented_control(
        ...     "Tool",
        ...     options=option_map.keys(),
        ...     format_func=lambda option: option_map[option],
        ...     selection_mode="single",
        ... )
        >>> st.write(
        ...     "Your selected option: "
        ...     f"{None if selection is None else option_map[selection]}"
        ... )

        .. output::
           https://doc-segmented-control-single.streamlit.app/
           height: 200px

        """
        return self._internal_button_group(
            options,
            label=label,
            selection_mode=selection_mode,
            default=default,
            required=required,
            format_func=format_func,
            key=key,
            help=help,
            style="segmented_control",
            on_change=on_change,
            args=args,
            kwargs=kwargs,
            disabled=disabled,
            label_visibility=label_visibility,
            width=width,
            wrap=wrap,
            size=size,
            bind=bind,
            persist_state=persist_state,
        )

    @gather_metrics("_internal_button_group")
    def _internal_button_group(
        self,
        options: OptionSequence[V],
        *,
        key: Key | None = None,
        default: Sequence[V] | V | None = None,
        selection_mode: Literal["single", "multi"] = "single",
        required: bool = False,
        disabled: bool = False,
        format_func: Callable[[Any], str] | None = None,
        style: Literal["pills", "segmented_control"] = "segmented_control",
        on_change: WidgetCallback | OnChangeMode | None = None,
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        label: str | None = None,
        label_visibility: LabelVisibility = "visible",
        help: str | None = None,
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> list[V] | V | None:
        # Keep omitted labels as None so _build_proto can leave proto.label
        # unset; the frontend treats that as collapsed. Coercing None to ""
        # would write an empty visible label and change the element id.
        if label is not None:
            label = maybe_raise_label_warnings(label, label_visibility)
        else:
            validate_label_visibility(label_visibility)

        # Validate required with multi-select
        if required and selection_mode == "multi":
            raise StreamlitIncompatibleParametersError(
                "required=True",
                "selection_mode='multi'",
                explanation="`required` is only supported for single-select mode.",
            )

        # Use str as default format_func
        actual_format_func: Callable[[Any], str] = format_func or str

        def _transformed_format_func(option: V) -> ButtonGroupProto.Option:
            """If option starts with a material icon or an emoji, we extract it to send
            it parsed to the frontend.

            Note: The icon is only extracted if it's followed by a space or is the
            entire content (icon-only).
            """
            icon, content = _split_leading_icon(actual_format_func(option))
            return ButtonGroupProto.Option(content=content, content_icon=icon or None)

        def wire_format_func(option: Any) -> str:
            # The label the browser shows and sends back, which can differ from
            # format_func's by edge whitespace, so the serde reads and writes it.
            return _browser_label(actual_format_func(option))

        indexable_options = convert_to_sequence_and_check_comparable(options)
        default_values = get_default_indices(indexable_options, default)

        # Create string-based mappings for the serde
        formatted_options: list[str] = []
        formatted_option_to_option_index: dict[str, int] = {}
        for index, option in enumerate(indexable_options):
            formatted = wire_format_func(option)
            formatted_options.append(formatted)
            # If formatted labels are duplicated, the last one wins. We keep this
            # behavior to mirror radio/selectbox/multiselect.
            formatted_option_to_option_index[formatted] = index

        # Look up the currently-stored session-state value to use as a stale-wire
        # fallback in the serde. When format_func changes dynamically, deserialize
        # would otherwise pass a stale wire label through, so the boundary check
        # would refuse a correct browser's echo of the selection it holds. Using the
        # last known valid value as a fallback keeps the comparison equal.
        # Value resolution (this fallback, keeping on_change quiet) and label resync
        # (the wire-vs-fresh-serialization check in _button_group that decides whether
        # to resend set_value) are independent paths; both are required so on_change
        # stays quiet while the frontend still gets the updated labels.
        _ss_fallback_single: V | None = None
        _ss_fallback_multi: list[V] | None = None
        if key is not None:
            try:
                # KeyError is raised if the key hasn't been set yet (first run).
                # Any other exception is caught defensively to avoid breaking rendering.
                _ss_val = get_session_state()[str(key)]
                if selection_mode == "single":
                    if _ss_val is not None and _ss_val in indexable_options:
                        _ss_fallback_single = cast("V", _ss_val)
                elif isinstance(_ss_val, list):
                    _valid = cast(
                        "list[V]",
                        [v for v in _ss_val if v in indexable_options],
                    )
                    if _valid:
                        _ss_fallback_multi = _valid
            except Exception:  # noqa: S110
                pass  # KeyError (key not yet set) or other SS error; safe to ignore

        # Create appropriate serde based on selection mode.
        serializer: WidgetSerializer[Any]
        deserializer: WidgetDeserializer[Any]
        validator: WidgetValidator
        if selection_mode == "multi":
            multi_serde = _MultiSelectButtonGroupSerde[V](
                indexable_options,
                formatted_options=formatted_options,
                formatted_option_to_option_index=formatted_option_to_option_index,
                default_option_indices=default_values,
                format_func=wire_format_func,
                session_state_fallback=_ss_fallback_multi,
            )
            serializer = multi_serde.serialize
            deserializer = cast("WidgetDeserializer[Any]", multi_serde.deserialize)
            validator = multi_serde.validate
        else:
            single_serde = _SingleSelectButtonGroupSerde[V](
                indexable_options,
                formatted_options=formatted_options,
                formatted_option_to_option_index=formatted_option_to_option_index,
                default_option_index=default_values[0] if default_values else None,
                format_func=wire_format_func,
                session_state_fallback=_ss_fallback_single,
                required=required,
                in_form=is_in_form(self.dg),
            )
            serializer = single_serde.serialize
            deserializer = cast("WidgetDeserializer[Any]", single_serde.deserialize)
            validator = single_serde.validate

        # Single call to _button_group with the appropriate serde
        result: RegisterWidgetResult[Any] = self._button_group(
            indexable_options,
            default=default_values,
            selection_mode=selection_mode,
            required=required,
            disabled=disabled,
            format_func=_transformed_format_func,
            key=key,
            help=help,
            style=style,
            serializer=serializer,
            deserializer=deserializer,
            validator=validator,
            on_change=on_change,
            args=args,
            kwargs=kwargs,
            label=label,
            label_visibility=label_visibility,
            width=width,
            wrap=wrap,
            size=size,
            options_format_func=wire_format_func,
            bind=bind,
            persist_state=persist_state,
            string_formatted_options=formatted_options,
        )

        # Handle return type based on selection mode
        if selection_mode == "multi":
            multi_res = cast("RegisterWidgetResult[list[V] | list[V | str]]", result)
            multi_res = maybe_coerce_enum_sequence(
                multi_res, options, indexable_options
            )
            return cast("list[V]", multi_res.value)

        single_res = cast("RegisterWidgetResult[V | str | None]", result)
        single_res = maybe_coerce_enum(single_res, options, indexable_options)
        return cast("V | None", single_res.value)

    def _button_group(
        self,
        indexable_options: Sequence[Any],
        *,
        key: Key | None = None,
        default: list[int] | None = None,
        selection_mode: SelectionMode = "single",
        required: bool = False,
        disabled: bool = False,
        style: Literal["pills", "segmented_control"] = "segmented_control",
        format_func: Callable[[V], ButtonGroupProto.Option] | None = None,
        deserializer: WidgetDeserializer[T],
        serializer: WidgetSerializer[T],
        validator: WidgetValidator,
        on_change: WidgetCallback | OnChangeMode | None = None,
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        label: str | None = None,
        label_visibility: LabelVisibility = "visible",
        help: str | None = None,
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        options_format_func: Callable[[Any], str] | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
        string_formatted_options: list[str] | None = None,
    ) -> RegisterWidgetResult[T]:
        _maybe_raise_selection_mode_warning(selection_mode)

        parsed_selection_mode: ButtonGroupProto.ClickMode.ValueType = (
            ButtonGroupProto.SINGLE_SELECT
            if selection_mode == "single"
            else ButtonGroupProto.MULTI_SELECT
        )

        # when selection mode is a single-value selection, the default must be a single
        # value too.
        if (
            parsed_selection_mode == ButtonGroupProto.SINGLE_SELECT
            and default is not None
            and isinstance(default, Sequence)
            and len(default) > 1
        ):
            raise StreamlitAPIException(
                f"The default argument to `st.{style}` must be a single value when "
                "`selection_mode='single'`.",
                error_id="button-group-single-select-multiple-defaults",
            )

        if style not in {"pills", "segmented_control"}:
            raise StreamlitValueError("style", ["'pills'", "'segmented_control'"])

        size_proto = get_button_like_size_proto(size)

        key = to_key(key)
        on_change_callback = validate_on_change_mode(
            on_change,
            supported_modes=("rerun", "ignore"),
        )

        _default = default
        if default is not None and len(default) == 0:
            _default = None

        layout_config = create_layout_config(width=width, allow_content_width=True)

        check_widget_policies(self.dg, key, on_change_callback, default_value=_default)

        ctx = get_script_run_ctx()
        form_id = current_form_id(self.dg)
        formatted_options = (
            indexable_options
            if format_func is None
            else [
                format_func(indexable_options[index])
                for index, _ in enumerate(indexable_options)
            ]
        )

        element_id = compute_and_register_element_id(
            style,
            user_key=key,
            key_as_main_identity={"click_mode"},
            dg=self.dg,
            options=formatted_options,
            default=default,
            click_mode=parsed_selection_mode,
            style=style,
            width=width,
            label=label,
            help=help,
        )

        proto = _build_proto(
            element_id,
            formatted_options,
            default or [],
            disabled,
            form_id,
            click_mode=parsed_selection_mode,
            style=style,
            label=label,
            label_visibility=label_visibility,
            help=help,
            required=required,
            wrap=wrap,
            size=size_proto,
        )

        if bind == "query-params" and key is not None:
            proto.query_param_key = str(key)

        if isinstance(on_change, str) and on_change == "ignore":
            proto.ignore_rerun = True

        widget_state = register_widget(
            proto.id,
            on_change_handler=on_change_callback,
            args=args,
            kwargs=kwargs,
            deserializer=deserializer,
            serializer=serializer,
            validator=validator,
            ctx=ctx,
            value_type="string_array_value",
            disabled=disabled,
            bind=bind,
            persist_state=persist_state,
            clearable=True,
            formatted_options=string_formatted_options,
            max_array_length=1 if selection_mode == "single" else None,
        )

        # Validate and sync value with options for pills/segmented_control
        value_needs_reset = False
        current_value: Any = widget_state.value
        if options_format_func is not None:
            if selection_mode == "single":
                # Single select: validate and possibly reset to default
                default_index = default[0] if default else None
                current_value, value_needs_reset = validate_and_sync_value_with_options(
                    cast("T | None", widget_state.value),
                    indexable_options,
                    default_index,
                    key,
                    options_format_func,
                )
            else:
                # Multi select: filter out invalid values.
                # Options are Sequence[Any]. A list[T] | list[T | str] cast names
                # this method's value type variable, which ty cannot join with Any
                # through the helper's invariant list union.
                current_value, value_needs_reset = (
                    validate_and_sync_multiselect_value_with_options(
                        cast("list[Any]", widget_state.value),
                        indexable_options,
                        key,
                        options_format_func,
                    )
                )

        # Resend set_value when the selected option's formatted label changed
        # between reruns. The frontend tracks selection by label, so a stale
        # label (e.g. after a parent filter clears or a language switch remaps
        # every label) leaves the pill looking deselected even though the value
        # is unchanged.
        #
        # Compare this run's incoming wire labels (captured before this run's
        # serializer ran) against a fresh serialization, instead of relying on a
        # staleness signal raised inside deserialize (#15522), which the
        # interdependent-pills case can miss.
        #
        # The comparison is order-sensitive, so serialize must preserve the
        # frontend's selection order (locked by
        # test_multi_select_no_set_value_pushed_when_labels_unchanged); a
        # serialize-by-option-index change would spuriously churn set_value on
        # every multi-select rerun.
        correct_serialization = serializer(cast("T", current_value))
        labels_changed = (
            widget_state.incoming_serialized_values is not None
            and widget_state.incoming_serialized_values != correct_serialization
        )
        if value_needs_reset or widget_state.value_changed or labels_changed:
            proto.raw_values[:] = correct_serialization
            proto.set_value = True

        if ctx:
            # Save format function for AppTest to serialize values as strings
            save_for_app_testing(ctx, element_id, options_format_func or str)

        self.dg._enqueue(
            "button_group",
            proto,
            layout_config=layout_config,
            has_one_shot_effect=value_needs_reset
            or widget_state.value_changed
            or labels_changed,
            agent_props=agent_spec.element(
                # st.pills and st.segmented_control share this proto,
                # discriminated only by `style`.
                "pills" if style == "pills" else "segmented_control",
                key=element_id,
                action="value",
                # A second click on the selected option clears a single
                # selection, unless the widget requires one.
                clearable=selection_mode == "single" and not required,
                value_schema=agent_spec.STRING
                if selection_mode == "single"
                else agent_spec.list_of(agent_spec.STRING),
                label=label,
                # The labels the widget accepts, not the proto's display
                # content, which moves a leading icon into its own field.
                # Built only while recording: this argument runs before the
                # gate inside element().
                options=(
                    (
                        list(string_formatted_options)
                        if string_formatted_options is not None
                        else [option.content for option in proto.options]
                    )
                    if agent_spec.is_recording()
                    else None
                ),
                selection_mode=selection_mode,
                help=proto.help or None,
                required=proto.required,
                disabled=disabled,
                label_visibility=label_visibility,
                on_change="ignore" if on_change == "ignore" else "rerun",
            ),
        )

        # Return widget_state with possibly updated value
        if value_needs_reset:
            from streamlit.runtime.state.common import RegisterWidgetResult

            return RegisterWidgetResult(
                cast("T", current_value),
                widget_state.value_changed or value_needs_reset,
            )

        return widget_state

    @property
    def dg(self) -> DeltaGenerator:
        """The associated DeltaGenerator."""
        return cast("DeltaGenerator", self)
