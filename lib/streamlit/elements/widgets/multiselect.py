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
from functools import cached_property
from numbers import Integral
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Generic,
    Literal,
    TypeVar,
    cast,
    overload,
)

from streamlit.dataframe_util import OptionSequence, convert_anything_to_list
from streamlit.elements.lib import agent_spec
from streamlit.elements.lib.form_utils import current_form_id
from streamlit.elements.lib.layout_utils import (
    ButtonLikeSize,
    WidthWithoutContent,
    create_layout_config,
    get_button_like_size_proto,
)
from streamlit.elements.lib.options_selector_utils import (
    SelectWidgetFilterMode,
    convert_to_sequence_and_check_comparable,
    create_mappings,
    get_default_indices,
    maybe_coerce_enum_sequence,
    validate_and_sync_multiselect_value_with_options,
    validate_select_widget_filter_mode,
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
    save_for_app_testing,
    to_key,
)
from streamlit.errors import (
    StreamlitInvalidParameterTypeError,
    StreamlitSelectionCountExceedsMaxError,
    StreamlitValueError,
)
from streamlit.proto.MultiSelect_pb2 import MultiSelect as MultiSelectProto
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.scriptrunner import ScriptRunContext, get_script_run_ctx
from streamlit.runtime.state import (
    BindOption,
    OnChangeMode,
    PersistStateOption,
    WidgetArgs,
    WidgetCallback,
    WidgetKwargs,
    register_widget,
    validate_on_change_mode,
    widget_checks,
)
from streamlit.string_util import to_help_str
from streamlit.type_util import is_iterable

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from streamlit.delta_generator import DeltaGenerator
    from streamlit.runtime.state.widget_checks import Violation

T = TypeVar("T")

# Proto sentinel for ``select_all=True`` (always show the bulk action).
_SELECT_ALL_ALWAYS: Final = -1
# Default ``select_all`` threshold (show when 1000 or fewer are selectable).
_DEFAULT_SELECT_ALL: Final = 1000
# Integer thresholds are stored in an int32 proto field.
_SELECT_ALL_MAX_THRESHOLD: Final = 2**31 - 1


class MultiSelectSerde(Generic[T]):
    options: Sequence[T]
    formatted_options: list[str]
    formatted_option_to_option_index: dict[str, int]
    default_options_indices: list[int]
    format_func: Callable[[Any], str]
    max_selections: int | None
    accept_new_options: bool

    def __init__(
        self,
        options: Sequence[T],
        *,
        formatted_options: list[str],
        formatted_option_to_option_index: dict[str, int],
        default_options_indices: list[int] | None = None,
        format_func: Callable[[Any], str] = str,
        max_selections: int | None = None,
        accept_new_options: bool = False,
    ) -> None:
        """Initialize the MultiSelectSerde.

        We do not store an option_to_formatted_option mapping because the generic
        options might not be hashable, which would raise a RuntimeError. So we do
        two lookups: option -> index -> formatted_option[index].

        Parameters
        ----------
        options : Sequence[T]
            The sequence of selectable options.
        formatted_options : list[str]
            The string representations of each option. The formatted_options correspond
            to the options sequence by index.
        formatted_option_to_option_index : dict[str, int]
            A mapping from formatted option strings to their corresponding indices in
            the options sequence.
        default_options_indices : list[int] or None, optional
            The indices of the default options to use when no selection is made.
            If None, no default options are selected.
        format_func : Callable[[Any], str], optional
            Function to format options for comparison. Used to compare values by their
            string representation instead of using == directly. This is necessary because
            widget values are deepcopied, and for custom classes without __eq__, the
            deepcopied instances would fail identity comparison.
        max_selections : int or None, optional
            The most options a client may select, or None for no limit.
        accept_new_options : bool, optional
            Whether a client may send text that is not one of the options.
        """

        self.options = options
        self.formatted_options = formatted_options
        self.formatted_option_to_option_index = formatted_option_to_option_index
        self.default_options_indices = default_options_indices or []
        self.format_func = format_func
        self.max_selections = max_selections
        self.accept_new_options = accept_new_options

    @cached_property
    def _label_counts(self) -> Counter[str]:
        # Built on the first check, so a widget whose value never changes pays
        # nothing for it.
        return Counter(self.formatted_options)

    @cached_property
    def _default_repeats(self) -> Counter[str] | None:
        # Built on the first check, like the label counts.
        return widget_checks.repeats(
            self.formatted_options[i] for i in self.default_options_indices
        )

    def validate(
        self, ui_value: Sequence[str] | None, *, previous: Any = None, **_kwargs: Any
    ) -> Violation | None:
        """Refuse labels a client was not shown, too many, or a repeated one.

        A label may repeat as often as the held value or the default repeats
        it. The browser keeps every item it holds when the user adds options,
        so an author's ``default=["a", "a"]`` followed by "Select all" sends
        ``"a"`` twice, and a form that clears on submit sends that default
        back whatever the widget holds.
        """
        if ui_value is None:
            return None
        return widget_checks.items_of(
            self._label_counts,
            ui_value,
            max_items=self.max_selections,
            accept_new=self.accept_new_options,
            held=self._allowed_repeats(previous),
        )

    def _allowed_repeats(self, previous: Any) -> Counter[str] | None:
        """The repeats a client may send: the held value's and the default's."""
        held, default = self._held_repeats(previous), self._default_repeats
        if held is None or default is None:
            return held or default
        return held | default

    def _held_repeats(self, previous: Any) -> Counter[str] | None:
        """How often the held value lists each label, if it repeats one."""
        if previous is None:
            return None
        try:
            return widget_checks.repeats(self.serialize(previous))
        except Exception:  # pragma: no cover - defensive, serialize falls back to str
            # A value the serializer cannot read allows no repeats.
            return None

    def serialize(self, value: list[T | str] | list[T]) -> list[str]:
        converted_value = convert_anything_to_list(value)
        values: list[str] = []
        for v in converted_value:
            # Use format_func to find the formatted option instead of using
            # self.options.index(v) which relies on == comparison. This is necessary
            # because widget values are deepcopied, and for custom classes without
            # __eq__, the deepcopied instances would fail identity comparison.
            try:
                formatted_value = self.format_func(v)
            except Exception:
                # format_func failed (e.g., v is a string but format_func expects
                # an object with specific attributes). Use str(v) to ensure we append
                # a proper string, not the original object. This handles both cases:
                # - v is already a string -> str(v) returns it unchanged
                # - v is a custom object -> str(v) gives its string representation
                values.append(str(v))
                continue

            if formatted_value in self.formatted_option_to_option_index:
                values.append(formatted_value)
            else:
                # Value not found in options - it's likely a user-entered string
                # (when accept_new_options=True) or an invalid value. Use the
                # formatted string (not the original object) for type consistency.
                values.append(formatted_value)
        return values

    def deserialize(self, ui_value: list[str] | None) -> list[T | str] | list[T]:
        if ui_value is None:
            return [self.options[i] for i in self.default_options_indices]

        values: list[T | str] = []
        for v in ui_value:
            try:
                option_index = self.formatted_options.index(v)
                values.append(self.options[option_index])
            except ValueError:
                values.append(v)
        return values


def _get_default_count(default: Sequence[Any] | Any | None) -> int:
    if default is None:
        return 0
    if not is_iterable(default):
        return 1
    return len(cast("Sequence[Any]", default))


def _check_max_selections(
    selections: Sequence[Any] | Any | None, max_selections: int | None
) -> None:
    if max_selections is None:
        return

    default_count = _get_default_count(selections)
    if default_count > max_selections:
        raise StreamlitSelectionCountExceedsMaxError(
            current_selections_count=default_count, max_selections_count=max_selections
        )


# Annotated as ``object`` (not ``bool | int``) so the type-error branch below
# stays reachable for values users pass at runtime.
def _encode_select_all(select_all: object) -> int:
    """Validate ``select_all`` and encode it for the proto."""
    # Check bool before int so True encodes as always-show (-1), not 1.
    if isinstance(select_all, bool):
        return _SELECT_ALL_ALWAYS if select_all else 0
    if isinstance(select_all, int):
        if select_all < 0:
            raise StreamlitValueError(
                "select_all",
                ["True", "False", "a non-negative integer"],
                detail=(
                    "When using an int, `select_all` must be a non-negative integer."
                ),
            )
        # Clamp to the int32 max; a threshold that large is always-show for
        # realistic lists.
        return min(select_all, _SELECT_ALL_MAX_THRESHOLD)
    raise StreamlitInvalidParameterTypeError(
        "select_all",
        type(select_all).__name__,
        ["bool", "int"],
    )


class MultiSelectMixin:
    @overload
    def multiselect(
        self,
        label: str,
        options: OptionSequence[T],
        default: Any | None = None,
        format_func: Callable[[Any], str] = str,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        max_selections: int | None = None,
        placeholder: str | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        accept_new_options: Literal[False] = False,
        filter_mode: SelectWidgetFilterMode = "fuzzy",
        select_all: bool | int = _DEFAULT_SELECT_ALL,
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        wrap: bool | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> list[T]: ...

    @overload
    def multiselect(
        self,
        label: str,
        options: OptionSequence[T],
        default: Any | None = None,
        format_func: Callable[[Any], str] = str,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        max_selections: int | None = None,
        placeholder: str | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        accept_new_options: Literal[True] = True,
        filter_mode: SelectWidgetFilterMode = "fuzzy",
        select_all: bool | int = _DEFAULT_SELECT_ALL,
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        wrap: bool | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> list[T | str]: ...

    @overload
    def multiselect(
        self,
        label: str,
        options: OptionSequence[T],
        default: Any | None = None,
        format_func: Callable[[Any], str] = str,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        max_selections: int | None = None,
        placeholder: str | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        accept_new_options: bool = False,
        filter_mode: SelectWidgetFilterMode = "fuzzy",
        select_all: bool | int = _DEFAULT_SELECT_ALL,
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        wrap: bool | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> list[T] | list[T | str]: ...

    @gather_metrics("multiselect")
    def multiselect(
        self,
        label: str,
        options: OptionSequence[T],
        default: Any | None = None,
        format_func: Callable[[Any], str] = str,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        max_selections: int | None = None,
        placeholder: str | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        accept_new_options: bool = False,
        filter_mode: SelectWidgetFilterMode = "fuzzy",
        select_all: bool | int = _DEFAULT_SELECT_ALL,
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        wrap: bool | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> list[T] | list[T | str]:
        r"""Display a multiselect widget.
        The multiselect widget starts as empty.

        Users can select several options at once by pasting a list of labels
        separated by newlines, tabs, or commas. Labels must match exactly,
        including case. Values that can't be added stay in the input.

        Parameters
        ----------
        label : str
            A short label explaining to the user what this select widget is for.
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

        options : Iterable
            Labels for the select options in an ``Iterable``. This can be a
            ``list``, ``set``, or anything supported by ``st.dataframe``. If
            ``options`` is dataframe-like, the first column will be used. Each
            label will be cast to ``str`` internally by default.

        default : Iterable of V, V, or None
            List of default values. Can also be a single value.

        format_func : function
            Function to modify the display of the options. It receives
            the raw option as an argument and should output the label to be
            shown for that option. This has no impact on the return value of
            the command.

        key : str, int, or None
            An optional string or integer to use as the unique key for
            the widget. If this is ``None`` (default), a key will be
            generated for the widget based on the values of the other
            parameters. No two widgets may have the same key. Assigning
            a key stabilizes the widget's identity and preserves its
            state across reruns even when other parameters change.

            .. note::
               Changing ``max_selections`` or ``accept_new_options``
               resets the widget even when a key is provided.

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
            How the multiselect should respond to value changes. This controls
            whether or not Streamlit reruns the app when the user interacts
            with the multiselect. ``on_change`` can be one of the following:

            - ``"rerun"`` (default): Streamlit will rerun the app when the
              user commits a new value (selecting or removing options,
              select-all / select matches, pasting a list of options,
              clearing, or adding a new option when
              ``accept_new_options=True``). Filtering or typing alone does
              not commit.

            - ``"ignore"``: Streamlit will not rerun the app when the user
              commits a new value. The multiselect still updates in the UI.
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

        max_selections : int or None
            The max selections that can be selected at a time. If this is
            ``None`` (default), there is no limit on the number of selections.
            If this is an integer, it must be positive.

        placeholder : str or  None
            A string to display when no options are selected.
            If this is ``None`` (default), the widget displays placeholder text
            based on the widget's configuration:

            - "Choose options" is displayed when options are available and
              ``accept_new_options=False``.
            - "Choose or add options" is displayed when options are available
              and ``accept_new_options=True``.
            - "Add options" is displayed when no options are available and
              ``accept_new_options=True``.
            - "No options to select" is displayed when no options are available
              and ``accept_new_options=False``. The widget is also disabled in
              this case.

        disabled : bool
            An optional boolean that disables the multiselect widget if set
            to ``True``. The default is ``False``.

        label_visibility : "visible", "hidden", or "collapsed"
            The visibility of the label. The default is ``"visible"``. If this
            is ``"hidden"``, Streamlit displays an empty spacer instead of the
            label, which can help keep the widget aligned with other widgets.
            If this is ``"collapsed"``, Streamlit displays no label or spacer.

        accept_new_options : bool
            Whether the user can add selections that aren't included in ``options``.
            If this is ``False`` (default), the user can only select from the
            items in ``options``. If this is ``True``, the user can enter new
            items that don't exist in ``options``.

            When a user enters and selects a new item, it is included in the
            widget's returned list as a string. The new item is not added to
            the widget's drop-down menu. Streamlit will use a case-insensitive
            match from ``options`` before adding a new item, and a new item
            can't be added if a case-insensitive match is already selected. The
            ``max_selections`` argument is still enforced.

            Users can add several new items at once by pasting a list
            separated by newlines or tabs. Pasted items match existing labels
            case-sensitively. A comma can be part of a new item, so a line is
            only split on commas if every entry is an existing label or already
            selected.

        filter_mode : "fuzzy", "contains", "prefix", or None
            The matching mode used to filter options while the user types.
            If this is ``"fuzzy"`` (default), options are matched by in-order
            subsequence and sorted by match score. If this is ``"contains"``,
            options are matched by case-insensitive substring. If this is
            ``"prefix"``, options are matched by case-insensitive prefix. If
            this is ``None``, typing and pasting are disabled and the options
            are not filtered.

            ``filter_mode=None`` is incompatible with
            ``accept_new_options=True``.

        select_all : bool or int
            Visibility of the dropdown's "Select all" or "Select X matches"
            option. ``1000`` (default) shows the option when 1000 or fewer
            options are selectable.

            Selectable options are unselected items from ``options``. When
            the user is searching, only matching unselected items count.
            Custom values added with ``accept_new_options`` do not count.
            ``max_selections`` does not change this count, but the option is
            hidden when ``max_selections`` is already reached. The option is
            never shown when fewer than two selectable options remain.

            This can be one of the following:

            - ``True``: Always show the option when two or more selectable
              options remain. This re-enables bulk-select on lists larger
              than the default 1000 threshold. Use it only for manageable
              option counts; selecting thousands of values at once can
              freeze the browser (see `#15299
              <https://github.com/streamlit/streamlit/issues/15299>`_).
            - ``False``: Never show the option.
            - A non-negative integer: Show the option when the selectable
              count is at or below this threshold. ``0`` never shows the
              option (same as ``False``), and ``1`` never shows it either
              because two selectable options are always required.

            When no dropdown item is keyboard-focused, Enter commits the
            first visible row. If this option is shown, that row is first,
            so Enter bulk-selects. Pass ``False`` so Enter selects the first
            match instead. With ``accept_new_options=True``, Enter creates a
            typed value only when it matches no existing option. To add a
            prefix that also matches an option, use ArrowDown or click
            ``Add: …``.

        width : "stretch" or int
            The width of the multiselect widget. This can be one of the
            following:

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

        wrap : bool or None
            Whether the selected-value chips can wrap onto multiple rows. This
            can be one of the following:

            - ``None`` (default): Streamlit chooses the wrapping behavior based
              on the layout. Inside a horizontal container or when directly
              placed in a column (not nested in another container), the chips
              stay in a single row and the chip
              area scrolls horizontally; in other layouts, the chips wrap onto
              additional rows.
            - ``True``: If the selected chips are too wide for the widget, they
              wrap onto additional rows and the widget grows taller.
            - ``False``: The selected chips stay in a single row at a fixed
              height. If they don't fit, the chip area scrolls horizontally
              while the clear and dropdown controls stay pinned.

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
            widget. Invalid query parameter values are ignored and
            removed from the URL. Multiple selections use repeated
            parameters (e.g., ``?tags=Red&tags=Blue``). Duplicates are
            deduplicated. If ``max_selections`` is set, excess values
            are truncated. When ``accept_new_options`` is ``True``, any
            value is accepted.

            When ``on_change="ignore"``, the URL is updated as soon as the
            value is committed (selecting or removing options, select-all /
            select matches, pasting a list, clearing, or adding a new option);
            typing or
            filtering alone does not update it. As with widgets inside a
            form, the URL can show a value that Python hasn't received yet.
            Python receives the new value on the next rerun, so a page
            load or share uses the updated URL value.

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
        list
            A list of the selected options.

            The list contains copies of the selected options, not the originals.

        Examples
        --------
        **Example 1: Use a basic multiselect widget**

        You can declare one or more initial selections with the ``default``
        parameter.

        >>> import streamlit as st
        >>>
        >>> options = st.multiselect(
        ...     "What are your favorite colors?",
        ...     ["Green", "Yellow", "Red", "Blue"],
        ...     default=["Yellow", "Red"],
        ... )
        >>>
        >>> st.write("You selected:", options)

        .. output::
           https://doc-multiselect.streamlit.app/
           height: 350px

        **Example 2: Let users to add new options**

        To allow users to enter and select new options that aren't included in
        the ``options`` list, use the ``accept_new_options`` parameter. To
        prevent users from adding an unbounded number of new options, use the
        ``max_selections`` parameter.

        >>> import streamlit as st
        >>>
        >>> options = st.multiselect(
        ...     "What are your favorite cat names?",
        ...     ["Jellybeans", "Fish Biscuit", "Madam President"],
        ...     max_selections=5,
        ...     accept_new_options=True,
        ... )
        >>>
        >>> st.write("You selected:", options)

        .. output::
           https://doc-multiselect-accept-new-options.streamlit.app/
           height: 350px

        **Example 3: Disable Select all**

        Hide the "Select all" option so the first dropdown row is the first
        matching option instead of a bulk action. Enter then selects that
        match.

        >>> import streamlit as st
        >>>
        >>> clients = st.multiselect(
        ...     "Select clients",
        ...     ["Acme", "Globex", "Initech", "Umbrella", "Wayne"],
        ...     select_all=False,
        ... )
        >>>
        >>> st.write("You selected:", clients)

        .. output::
           https://doc-multiselect-select-all.streamlit.app/
           height: 350px

        """
        ctx = get_script_run_ctx()
        return self._multiselect(
            label=label,
            options=options,
            default=default,
            format_func=format_func,
            key=key,
            help=help,
            on_change=on_change,
            args=args,
            kwargs=kwargs,
            max_selections=max_selections,
            placeholder=placeholder,
            disabled=disabled,
            label_visibility=label_visibility,
            accept_new_options=accept_new_options,
            filter_mode=filter_mode,
            select_all=select_all,
            width=width,
            size=size,
            wrap=wrap,
            bind=bind,
            persist_state=persist_state,
            ctx=ctx,
        )

    def _multiselect(
        self,
        label: str,
        options: OptionSequence[T],
        default: Any | None = None,
        format_func: Callable[[Any], str] = str,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        max_selections: int | None = None,
        placeholder: str | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        accept_new_options: bool = False,
        filter_mode: SelectWidgetFilterMode = "fuzzy",
        select_all: bool | int = _DEFAULT_SELECT_ALL,
        width: WidthWithoutContent = "stretch",
        size: ButtonLikeSize | None = None,
        wrap: bool | None = None,
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
        ctx: ScriptRunContext | None = None,
    ) -> list[T] | list[T | str]:
        key = to_key(key)
        size_proto = get_button_like_size_proto(size)
        on_change_callback = validate_on_change_mode(
            on_change,
            supported_modes=("rerun", "ignore"),
        )

        widget_name = "multiselect"
        check_widget_policies(
            self.dg,
            key,
            on_change_callback,
            default_value=default,
        )
        label = maybe_raise_label_warnings(label, label_visibility)

        if max_selections is not None:
            # Numpy integers are Integral but not int; bool is both and is rejected.
            max_selections_value: object = max_selections
            if (
                isinstance(max_selections_value, bool)
                or not isinstance(max_selections_value, Integral)
                or max_selections_value < 1
            ):
                raise StreamlitValueError(
                    "max_selections",
                    ["a positive integer"],
                    detail=(
                        "To disable `st.multiselect`, use `disabled=True`."
                        if isinstance(max_selections_value, Integral)
                        and max_selections_value == 0
                        else None
                    ),
                )

        indexable_options = convert_to_sequence_and_check_comparable(options)
        formatted_options, formatted_option_to_option_index = create_mappings(
            indexable_options, format_func
        )

        default_values = get_default_indices(indexable_options, default)

        # Convert empty string to single space to distinguish from None:
        # - None (default) → "" → Frontend shows contextual placeholders
        # - "" (explicit empty) → " " → Frontend shows empty placeholder
        # - "Custom" → "Custom" → Frontend shows custom placeholder
        if placeholder == "":
            placeholder = " "

        proto_filter_mode = validate_select_widget_filter_mode(
            filter_mode,
            accept_new_options=accept_new_options,
        )
        encoded_select_all = _encode_select_all(select_all)

        form_id = current_form_id(self.dg)
        element_id = compute_and_register_element_id(
            widget_name,
            user_key=key,
            key_as_main_identity={
                "max_selections",
                "accept_new_options",
            },
            dg=self.dg,
            label=label,
            options=formatted_options,
            default=default_values,
            help=help,
            max_selections=max_selections,
            placeholder=placeholder,
            accept_new_options=accept_new_options,
            filter_mode=filter_mode,
            select_all=encoded_select_all,
            width=width,
        )

        proto = MultiSelectProto()
        proto.size = size_proto
        proto.id = element_id
        proto.default[:] = default_values
        proto.form_id = form_id
        proto.disabled = disabled
        proto.label = label
        proto.max_selections = max_selections or 0
        proto.placeholder = placeholder or ""
        proto.label_visibility.value = get_label_visibility_proto_value(
            label_visibility
        )
        proto.options[:] = formatted_options
        if help is not None:
            proto.help = to_help_str(help)
        proto.accept_new_options = accept_new_options
        proto.filter_mode = proto_filter_mode
        proto.select_all = encoded_select_all
        # wrap is layout-only and intentionally excluded from the element id
        # (see compute_and_register_element_id above), so toggling it never
        # resets the widget's value.
        if wrap is not None:
            proto.wrap = wrap

        # Set query param key if bound
        if bind == "query-params" and key is not None:
            proto.query_param_key = str(key)

        if isinstance(on_change, str) and on_change == "ignore":
            proto.ignore_rerun = True

        serde = MultiSelectSerde(
            indexable_options,
            formatted_options=formatted_options,
            formatted_option_to_option_index=formatted_option_to_option_index,
            default_options_indices=default_values,
            format_func=format_func,
            max_selections=max_selections,
            accept_new_options=accept_new_options,
        )

        widget_state = register_widget(
            proto.id,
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
            # Multiselect is always clearable: users can always remove all
            # selections, so ?key= (empty URL param) should clear to [].
            clearable=True,
            # Pass formatted_options so _seed_widget_from_url can filter out
            # invalid option strings from URLs. Not passed when
            # accept_new_options=True since any string is valid.
            formatted_options=None if accept_new_options else formatted_options,
            # Pass max_selections so _seed_widget_from_url can truncate
            # URL-seeded arrays that exceed the limit, instead of crashing.
            max_array_length=max_selections,
        )

        # A client value over the limit was refused before this run, so only
        # the author's `default` or a session-state value can raise here.
        _check_max_selections(widget_state.value, max_selections)

        widget_state = maybe_coerce_enum_sequence(
            widget_state, options, indexable_options
        )

        if accept_new_options:
            # accept_new_options is True, so we keep the user-entered values.
            current_values = widget_state.value
            value_needs_reset = False
        else:
            # Validate the current values against the new options.
            # If values are no longer valid (not in options), filter them out.
            # This handles the case where options change dynamically and the
            # previously selected values are no longer available.
            current_values, value_needs_reset = (
                validate_and_sync_multiselect_value_with_options(
                    widget_state.value, indexable_options, key, format_func
                )
            )

        correct_serialization = serde.serialize(current_values)
        # After a format_func change (such as a language switch), resend the
        # held value's new labels so the browser's next edit doesn't send stale
        # labels that the server refuses. Skip when accept_new_options is set
        # so user-entered text is kept as entered rather than overwritten.
        labels_changed = (
            not accept_new_options
            and widget_state.incoming_serialized_values is not None
            and widget_state.incoming_serialized_values != correct_serialization
        )
        if value_needs_reset or widget_state.value_changed or labels_changed:
            proto.raw_values[:] = correct_serialization
            proto.set_value = True

        layout_config = create_layout_config(width=width)

        if ctx:
            save_for_app_testing(ctx, element_id, format_func)

        self.dg._enqueue(
            widget_name,
            proto,
            layout_config=layout_config,
            has_one_shot_effect=value_needs_reset
            or widget_state.value_changed
            or labels_changed,
            agent_props=agent_spec.element(
                widget_name,
                key=element_id,
                action="value",
                value_schema=agent_spec.list_of(agent_spec.STRING),
                label=label,
                # The formatted options a client must send back, not the
                # author's Python objects.
                options=formatted_options,
                help=proto.help or None,
                # The wire form encodes an explicit empty placeholder as a
                # single space; report the public empty value.
                placeholder="" if placeholder == " " else placeholder,
                max_selections=max_selections,
                accept_new_options=accept_new_options,
                filter_mode=filter_mode,
                disabled=disabled,
                label_visibility=label_visibility,
                on_change="ignore" if on_change == "ignore" else "rerun",
            ),
        )

        return current_values

    @property
    def dg(self) -> DeltaGenerator:
        """The associated DeltaGenerator."""
        return cast("DeltaGenerator", self)
