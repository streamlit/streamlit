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
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    TypeGuard,
    TypeVar,
    cast,
    overload,
)

from streamlit.dataframe_util import OptionSequence, convert_anything_to_list
from streamlit.elements.lib import agent_spec
from streamlit.elements.lib.form_utils import current_form_id
from streamlit.elements.lib.layout_utils import create_layout_config
from streamlit.elements.lib.options_selector_utils import (
    create_mappings,
    index_,
    maybe_coerce_enum,
    maybe_coerce_enum_sequence,
    validate_and_sync_range_value_with_options,
    validate_and_sync_value_with_options,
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
    StreamlitDefaultNotInOptionsError,
    StreamlitMissingRequiredParameterError,
)
from streamlit.proto.Slider_pb2 import Slider as SliderProto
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
    validate_on_change_mode,
    widget_checks,
)
from streamlit.string_util import to_help_str
from streamlit.type_util import check_python_comparable

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from streamlit.delta_generator import DeltaGenerator
    from streamlit.elements.lib.layout_utils import WidthWithoutContent
    from streamlit.runtime.state.common import RegisterWidgetResult
    from streamlit.runtime.state.widget_checks import Violation

T = TypeVar("T")


def _is_range_value(value: T | Sequence[T]) -> TypeGuard[Sequence[T]]:
    return isinstance(value, (list, tuple))


class _UnknownLabel(str):  # noqa: FURB189 - must stay a str
    """An unknown wire label that ``serialize`` returns verbatim instead of passing to ``format_func``."""

    __slots__ = ()


class SelectSliderSerde(Generic[T]):
    """Serializer/deserializer for select_slider widget values.

    Uses formatted option strings for robust handling of dynamic option changes.
    """

    def __init__(
        self,
        options: Sequence[T],
        *,
        formatted_options: list[str],
        formatted_option_to_index: dict[str, int],
        default_indices: list[int],
        format_func: Callable[[Any], str] = str,
    ) -> None:
        self.options = options
        self.formatted_options = formatted_options
        self.formatted_option_to_index = formatted_option_to_index
        self.default_indices = default_indices
        self.format_func = format_func

    @cached_property
    def _label_counts(self) -> Counter[str]:
        # Built on the first check, so a widget whose value never changes pays
        # nothing for it.
        return Counter(self.formatted_options)

    @cached_property
    def _first_indexes(self) -> dict[str, int]:
        # The first option that shows each label. `formatted_option_to_index`
        # holds the last one, which is the same unless options share a label.
        if len(self.formatted_option_to_index) == len(self.formatted_options):
            return self.formatted_option_to_index
        indexes: dict[str, int] = {}
        for index, label in enumerate(self.formatted_options):
            indexes.setdefault(label, index)
        return indexes

    @property
    def is_range(self) -> bool:
        return len(self.default_indices) >= 2

    def validate(
        self, ui_value: Sequence[str] | None, **_kwargs: Any
    ) -> Violation | None:
        """Refuse a label a client was not shown, or a value of the wrong shape.

        A single slider sends one label. A range sends two, its lower end
        first, and may repeat a label, as both ends of an empty range do.
        """
        if ui_value is None:
            return None
        violation = widget_checks.item_count(
            ui_value, allowed=(2,) if self.is_range else (1,)
        )
        if violation is not None:
            return violation
        violation = widget_checks.items_of(self._label_counts, ui_value, unique=False)
        if widget_checks.browser_refuses(violation) or not self.is_range:
            return violation
        # Every label names an option here. The browser sends the labels of
        # the two options it holds, so a label several options share can stand
        # for any of them: the range is ordered if some choice of options is.
        low, high = ui_value
        order = widget_checks.ordered(
            [self._first_indexes[low], self.formatted_option_to_index[high]]
        )
        return order or violation

    def is_reversed(self, range_value: tuple[T, T]) -> bool:
        """Whether a range of current options lists its upper end first.

        This applies the order rule ``validate`` does.
        """
        low, high = self.serialize(range_value)
        return self._first_indexes[low] > self.formatted_option_to_index[high]

    def repair(self, wire: list[str], violation: Violation) -> list[str] | None:
        """Replace a link's labels that name no option with the default's.

        A select slider is never empty, so it holds a value of its default's
        shape: each unknown label takes the default's label at its position.
        Return None for any other violation, so URL seeding clears the param.
        """
        positions = violation.detail.get("positions")
        if violation.kind != "not_an_option" or positions is None:
            return None
        default_wire = self.serialize(self.deserialize(None))
        return [
            default_wire[position] if position in positions else item
            for position, item in enumerate(wire)
        ]

    def _get_default(self, is_range: bool) -> T | tuple[T, T]:
        """Return the default value based on default_indices."""
        if is_range or len(self.default_indices) >= 2:
            end_idx = (
                self.default_indices[1]
                if len(self.default_indices) > 1
                else len(self.options) - 1
            )
            return (self.options[self.default_indices[0]], self.options[end_idx])
        return self.options[self.default_indices[0]]

    def serialize(self, v: T | tuple[T, T] | list[T] | str) -> list[str]:
        """Convert option value(s) to formatted string list."""
        if isinstance(v, (tuple, list)):
            # A range slider always serializes a sequence element-wise, as does
            # any sequence containing an _UnknownLabel from deserialize().
            if not self.is_range and not any(isinstance(x, _UnknownLabel) for x in v):
                # An option can itself be a tuple or list, such as ("Med", 2).
                # Match it by label so deep-copied objects without __eq__ still
                # match, and require the same sequence type so a tuple range
                # from session_state never matches an option that only formats
                # alike.
                try:
                    formatted = self.format_func(v)
                    idx = self.formatted_option_to_index.get(formatted)
                    if idx is not None and type(self.options[idx]) is type(v):
                        return [formatted]
                except Exception:  # noqa: S110
                    pass
            return [self._format(x) for x in v]

        return [self._format(v)]

    def _format(self, v: Any) -> str:
        if isinstance(v, _UnknownLabel):
            # A label the deserializer passed through, such as a URL value
            # that names no option. format_func may turn it into another
            # option's label, so it stays as it arrived.
            return str(v)
        try:
            return self.format_func(v)
        except Exception:
            # Keep a wire representation if format_func fails so the validator
            # can check membership separately.
            return str(v)

    def deserialize(self, ui_value: list[str] | None) -> T | tuple[T, T] | str:
        """Convert formatted string list back to option value(s).

        A label that names no option passes through as the label, and a
        wrong number of labels as a tuple, so neither reads as the stored
        value: ``validate`` refuses both.
        """
        is_range = self.is_range

        if ui_value is None:
            return self._get_default(is_range=is_range)

        # Look up each string value. An unknown label keeps no index. A label
        # several options share names the last of them, except at a range's
        # lower end, which takes the first, so a range validate accepts reads
        # in order.
        results: list[tuple[int | None, T | str]] = []
        for position, s in enumerate(ui_value):
            idx = self.formatted_option_to_index.get(s)
            if idx is not None and is_range and position == 0:
                idx = self._first_indexes[s]
            if idx is not None and idx < len(self.options):
                results.append((idx, self.options[idx]))
            else:
                results.append((None, _UnknownLabel(s)))

        if len(results) != (2 if is_range else 1):
            return cast("tuple[T, T]", tuple(item for _, item in results))

        if is_range:
            (start_idx, start), (end_idx, end) = results
            # Ensure start <= end by returning deserialized range value in
            # ascending order. A range with an unknown end has no order.
            if start_idx is not None and end_idx is not None and start_idx > end_idx:
                return cast("tuple[T, T]", (end, start))
            return cast("tuple[T, T]", (start, end))

        return results[0][1]


class SelectSliderMixin:
    @overload
    def select_slider(
        self,
        label: str,
        options: OptionSequence[T],
        value: tuple[T, T] | list[T],
        format_func: Callable[[Any], Any] = str,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> tuple[T, T]: ...

    @overload
    def select_slider(
        self,
        label: str,
        options: OptionSequence[T] = (),
        value: T | None = None,
        format_func: Callable[[Any], Any] = str,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> T: ...

    @gather_metrics("select_slider")
    def select_slider(
        self,
        label: str,
        options: OptionSequence[T] = (),
        value: T | Sequence[T] | None = None,
        format_func: Callable[[Any], Any] = str,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        *,  # keyword-only arguments:
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        width: WidthWithoutContent = "stretch",
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> T | tuple[T, T]:
        r"""
        Display a slider widget to select items from a list.

        This also allows you to render a range slider by passing a two-element
        tuple or list as the ``value``.

        The difference between ``st.select_slider`` and ``st.slider`` is that
        ``select_slider`` accepts any datatype and takes an iterable set of
        options, while ``st.slider`` only accepts numerical or date/time data and
        takes a range as input.

        Parameters
        ----------
        label : str
            A short label explaining to the user what this slider is for.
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

            Each item in the iterable can optionally contain GitHub-flavored
            Markdown, subject to the same limitations described in the
            ``label`` parameter.

        value : a supported type or a tuple/list of supported types or None
            The value of the slider when it first renders. If a tuple/list
            of two values is passed here, then a range slider with those lower
            and upper bounds is rendered. For example, if set to `(1, 10)` the
            slider will have a selectable range between 1 and 10.
            Defaults to first option.

        format_func : function
            Function to modify the display of the labels from the options.
            argument. It receives the option as an argument and its output
            will be cast to str.

        key : str, int, or None
            An optional string or integer to use as the unique key for
            the widget. If this is ``None`` (default), a key will be
            generated for the widget based on the values of the other
            parameters. No two widgets may have the same key. Assigning
            a key stabilizes the widget's identity and preserves its
            state across reruns even when other parameters change.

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
            How the select slider should respond to value changes. This controls
            whether or not Streamlit reruns the app when the user interacts
            with the select slider. ``on_change`` can be one of the following:

            - ``"rerun"`` (default): Streamlit will rerun the app when the
              user commits a new value (releasing a drag, clicking the
              track, or using the arrow keys).

            - ``"ignore"``: Streamlit will not rerun the app when the user
              commits a new value. The select slider still updates in the UI.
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
            An optional boolean that disables the select slider if set to
            ``True``. The default is ``False``.

        label_visibility : "visible", "hidden", or "collapsed"
            The visibility of the label. The default is ``"visible"``. If this
            is ``"hidden"``, Streamlit displays an empty spacer instead of the
            label, which can help keep the widget aligned with other widgets.
            If this is ``"collapsed"``, Streamlit displays no label or spacer.

        width : "stretch" or int
            The width of the slider widget. This can be one of the
            following:

            - ``"stretch"`` (default): The width of the widget matches the
              width of the parent container.
            - An integer specifying the width in pixels: The widget has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the widget matches the width
              of the parent container.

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

            Invalid query parameter values are ignored and removed
            from the URL. Range select sliders use repeated parameters
            (e.g., ``?color=red&color=blue``).

            When ``on_change="ignore"``, select slider interactions still update
            the URL immediately, the same as widgets inside a form. Python
            receives the new value on the next rerun. A page load or share
            uses the updated URL value.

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
        any value or tuple of any value
            The current value of the slider widget. The return type will match
            the data type of the value parameter.

            This contains copies of the selected options, not the originals.

        Examples
        --------
        >>> import streamlit as st
        >>>
        >>> color = st.select_slider(
        ...     "Select a color of the rainbow",
        ...     options=[
        ...         "red",
        ...         "orange",
        ...         "yellow",
        ...         "green",
        ...         "blue",
        ...         "indigo",
        ...         "violet",
        ...     ],
        ... )
        >>> st.write("My favorite color is", color)

        And here's an example of a range select slider:

        >>> import streamlit as st
        >>>
        >>> start_color, end_color = st.select_slider(
        ...     "Select a range of color wavelength",
        ...     options=[
        ...         "red",
        ...         "orange",
        ...         "yellow",
        ...         "green",
        ...         "blue",
        ...         "indigo",
        ...         "violet",
        ...     ],
        ...     value=("red", "blue"),
        ... )
        >>> st.write("You selected wavelengths between", start_color, "and", end_color)

        .. output::
           https://doc-select-slider.streamlit.app/
           height: 450px

        """
        ctx = get_script_run_ctx()
        return self._select_slider(
            label=label,
            options=options,
            value=value,
            format_func=format_func,
            key=key,
            help=help,
            on_change=on_change,
            args=args,
            kwargs=kwargs,
            disabled=disabled,
            label_visibility=label_visibility,
            ctx=ctx,
            width=width,
            bind=bind,
            persist_state=persist_state,
        )

    def _select_slider(
        self,
        label: str,
        options: OptionSequence[T] = (),
        value: T | Sequence[T] | None = None,
        format_func: Callable[[Any], Any] = str,
        key: Key | None = None,
        help: str | None = None,
        on_change: WidgetCallback | OnChangeMode | None = "rerun",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        disabled: bool = False,
        label_visibility: LabelVisibility = "visible",
        ctx: ScriptRunContext | None = None,
        width: WidthWithoutContent = "stretch",
        bind: BindOption = None,
        persist_state: PersistStateOption = None,
    ) -> T | tuple[T, T]:
        key = to_key(key)

        on_change_callback = validate_on_change_mode(
            on_change,
            supported_modes=("rerun", "ignore"),
        )

        check_widget_policies(
            self.dg,
            key,
            on_change_callback,
            default_value=value,
        )
        label = maybe_raise_label_warnings(label, label_visibility)

        opt = convert_anything_to_list(options)
        check_python_comparable(opt)

        if len(opt) == 0:
            raise StreamlitMissingRequiredParameterError(
                "options", detail="Provide at least one option."
            )

        def option_index(v: Any) -> int:
            try:
                return index_(opt, v)
            except ValueError:
                raise StreamlitDefaultNotInOptionsError(v) from None

        def as_index_list(v: Any) -> list[int]:
            if _is_range_value(v):
                slider_value = [option_index(val) for val in v]
                start, end = slider_value
                if start > end:
                    slider_value = [end, start]
                return slider_value
            # Simplify future logic by always making value a list
            if v is None:
                # Without a value, start at a `None` option or the first option.
                try:
                    return [index_(opt, v)]
                except ValueError:
                    return [0]
            return [option_index(v)]

        # Convert element to index of the elements
        slider_value = as_index_list(value)

        # Create formatted options and mapping for string-based storage
        formatted_options, formatted_option_to_option_index = create_mappings(
            opt, format_func
        )

        element_id = compute_and_register_element_id(
            "select_slider",
            user_key=key,
            key_as_main_identity=True,
            dg=self.dg,
            label=label,
            options=formatted_options,
            value=slider_value,
            help=help,
            width=width,
        )

        if value is None and isinstance(
            get_session_state().get_filtered_value(key), tuple
        ):
            # Session state holds a range, so this is a range slider. The ID is
            # already computed, so this does not change it.
            slider_value = [0, len(opt) - 1]

        slider_proto = SliderProto()
        slider_proto.id = element_id
        slider_proto.type = SliderProto.Type.SELECT_SLIDER
        slider_proto.label = label
        slider_proto.format = "%s"
        slider_proto.default[:] = slider_value
        slider_proto.min = 0
        slider_proto.max = len(opt) - 1
        slider_proto.step = 1  # default for index changes
        slider_proto.data_type = SliderProto.INT
        slider_proto.options[:] = formatted_options
        slider_proto.form_id = current_form_id(self.dg)
        slider_proto.disabled = disabled
        slider_proto.label_visibility.value = get_label_visibility_proto_value(
            label_visibility
        )
        if help is not None:
            slider_proto.help = to_help_str(help)

        if bind and key:
            slider_proto.query_param_key = str(key)

        if isinstance(on_change, str) and on_change == "ignore":
            slider_proto.ignore_rerun = True

        layout_config = create_layout_config(width=width)

        serde = SelectSliderSerde(
            opt,
            formatted_options=formatted_options,
            formatted_option_to_index=formatted_option_to_option_index,
            default_indices=slider_value,
            format_func=format_func,
        )

        widget_state = register_widget(
            slider_proto.id,
            on_change_handler=on_change_callback,
            args=args,
            kwargs=kwargs,
            deserializer=serde.deserialize,
            serializer=serde.serialize,
            validator=serde.validate,
            url_repairer=serde.repair,
            ctx=ctx,
            value_type="string_array_value",
            disabled=disabled,
            bind=bind,
            persist_state=persist_state,
            # Select sliders always have a value (no empty/cleared state in
            # the UI), so disallow empty URL params (e.g., ?key=).
            clearable=False,
            # Skip URL dedup: ?color=red&color=red is a valid zero-width
            # range. Single-mode duplicates are handled by validation.
            allow_url_duplicates=True,
        )
        if isinstance(widget_state.value, tuple):
            widget_state = maybe_coerce_enum_sequence(
                cast("RegisterWidgetResult[tuple[T, T]]", widget_state), options, opt
            )
        else:
            widget_state = maybe_coerce_enum(widget_state, options, opt)

        # Validate the current value against the new options.
        # If the value is no longer valid (not in options), reset to default.
        # This handles the case where options change dynamically and the
        # previously selected value is no longer available.
        # Determine if we're dealing with a range value based on the actual
        # widget state value, not just the value parameter (range can come from
        # session state even when value param is None).
        current_value: T | tuple[T, T]
        actual_is_range = isinstance(widget_state.value, tuple)
        if value is not None and actual_is_range != serde.is_range:
            # `value` switched between one option and a range, which keeps a
            # keyed slider's ID. The held value has the old shape, which the
            # validator would refuse on every rerun, so reset it.
            actual_is_range = serde.is_range
            current_value = cast("T | tuple[T, T]", serde.deserialize(None))
            value_needs_reset = True
            if key is not None:
                get_session_state().reset_state_value(key, current_value)
        elif actual_is_range:
            # Range value: validate using range-specific function.
            range_value = cast("tuple[T, T]", widget_state.value)
            validated_range, value_needs_reset = (
                validate_and_sync_range_value_with_options(
                    range_value,
                    opt,
                    slider_value,
                    key,
                    format_func,
                )
            )
            if (
                serde.is_range
                and not value_needs_reset
                and serde.is_reversed(validated_range)
            ):
                # Reordered options can reverse a held range, which the
                # validator would refuse when the browser sends it back.
                validated_range = (validated_range[1], validated_range[0])
                value_needs_reset = True
                if key is not None:
                    get_session_state().reset_state_value(key, validated_range)
            current_value = validated_range
        else:
            # Single value: use the standard validation function.
            validated_single, value_needs_reset = validate_and_sync_value_with_options(
                widget_state.value,
                opt,
                slider_value[0],
                key,
                format_func,
            )
            # validated_single is guaranteed to be T (not None) because
            # deserialize() always returns a default value, never None.
            current_value = cast("T", validated_single)

        serialized_value: list[str] | None = None
        # A format_func change, such as a language switch, leaves the browser
        # showing the held value's old labels, which the server would refuse on
        # the next run.
        labels_changed = False
        if widget_state.incoming_serialized_values is not None:
            serialized_value = serde.serialize(current_value)
            labels_changed = widget_state.incoming_serialized_values != serialized_value

        if value_needs_reset or widget_state.value_changed or labels_changed:
            if serialized_value is None:
                serialized_value = serde.serialize(current_value)
            slider_proto.raw_value[:] = serialized_value
            slider_proto.set_value = True

        if ctx:
            save_for_app_testing(ctx, element_id, format_func)

        self.dg._enqueue(
            "slider",
            slider_proto,
            layout_config=layout_config,
            has_one_shot_effect=value_needs_reset
            or widget_state.value_changed
            or labels_changed,
            agent_props=agent_spec.element(
                # st.slider and st.select_slider share this proto.
                "select_slider",
                key=element_id,
                action="value",
                value_schema=agent_spec.range_of(agent_spec.STRING)
                if actual_is_range
                else agent_spec.STRING,
                label=label,
                options=formatted_options,
                help=slider_proto.help or None,
                disabled=disabled,
                label_visibility=label_visibility,
                on_change="ignore" if on_change == "ignore" else "rerun",
            ),
        )
        return current_value

    @property
    def dg(self) -> DeltaGenerator:
        """The associated DeltaGenerator."""
        return cast("DeltaGenerator", self)
