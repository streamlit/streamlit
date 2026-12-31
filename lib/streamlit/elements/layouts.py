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
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property
from numbers import Integral
from typing import TYPE_CHECKING, Any, Literal, TypeAlias, cast, overload

from streamlit.delta_generator_singletons import get_dg_singleton_instance
from streamlit.deprecation_util import (
    make_use_container_width_warning,
    show_deprecation_warning,
)
from streamlit.elements.lib import agent_spec
from streamlit.elements.lib.layout_utils import (
    EXPANDABLE_TYPE_TO_PROTO_MAPPING,
    ButtonLikeSize,
    ExpandableType,
    Gap,
    Height,
    HorizontalAlignment,
    VerticalAlignment,
    Width,
    WidthWithoutContent,
    get_align,
    get_button_like_size_proto,
    get_gap_config,
    get_height_config,
    get_justify,
    get_width_config,
    is_int,
    validate_bool_arg,
    validate_height,
    validate_horizontal_alignment,
    validate_uint32_max,
    validate_vertical_alignment,
    validate_width,
    validate_wrap,
)
from streamlit.elements.lib.policies import check_widget_policies
from streamlit.elements.lib.theme_utils import ThemeConfig, serialize_theme_override
from streamlit.elements.lib.utils import Key, compute_and_register_element_id, to_key
from streamlit.errors import (
    StreamlitIncompatibleParametersError,
    StreamlitInvalidColumnSpecError,
    StreamlitInvalidParameterTypeError,
    StreamlitMissingRequiredParameterError,
    StreamlitValueError,
    StreamlitValueOutOfRangeError,
)
from streamlit.proto.Block_pb2 import Block as BlockProto
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.scriptrunner import get_script_run_ctx
from streamlit.runtime.state import (
    BindOption,
    get_session_state,
    register_widget,
    validate_on_change_mode,
    widget_checks,
)
from streamlit.string_util import validate_icon_or_emoji

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.elements.lib.dialog import Dialog, DialogWidth
    from streamlit.elements.lib.grid_container import GridContainer
    from streamlit.elements.lib.mutable_expander_container import ExpanderContainer
    from streamlit.elements.lib.mutable_popover_container import PopoverContainer
    from streamlit.elements.lib.mutable_status_container import StatusContainer
    from streamlit.elements.lib.mutable_tab_container import TabContainer
    from streamlit.runtime.state import (
        WidgetArgs,
        WidgetCallback,
        WidgetKwargs,
    )
    from streamlit.runtime.state.widget_checks import Violation

SpecType: TypeAlias = int | Sequence[int | float]

_GRID_COLUMNS_MIN = 1
# Keep in sync with GRID_AUTO_COLUMN_CAP in
# frontend/lib/src/components/core/Block/gridUtils.ts.
_GRID_COLUMNS_MAX = 24


@dataclass
class _ExpanderSerde:
    """Serializer/deserializer for expander widget state."""

    expanded: bool

    def serialize(self, v: bool) -> bool:
        return bool(v)

    def deserialize(self, ui_value: bool | None) -> bool:
        return ui_value if ui_value is not None else self.expanded


@dataclass
class _PopoverSerde:
    """Serializer/deserializer for popover widget state."""

    def serialize(self, v: bool) -> bool:
        return bool(v)

    def deserialize(self, ui_value: bool | None) -> bool:
        return ui_value if ui_value is not None else False


@dataclass
class _TabsSerde:
    """Serializer/deserializer for tabs widget state (active tab label)."""

    default_label: str
    labels: list[str]

    @cached_property
    def _label_counts(self) -> Counter[str]:
        # Built on the first check, so tabs a user never switches pay nothing
        # for it.
        return Counter(self.labels)

    def validate(self, ui_value: str | None, **_kwargs: Any) -> Violation | None:
        """Refuse a label that names no tab.

        Two tabs may share a label, and the browser sends it as shown.
        """
        if ui_value is None:
            return None
        return widget_checks.one_of(self._label_counts, ui_value)

    def serialize(self, v: str) -> str:
        return str(v)

    def deserialize(self, ui_value: str | None) -> str:
        return ui_value if ui_value is not None else self.default_label


def _reported_on_change(
    on_change: Literal["ignore", "rerun"] | WidgetCallback, *, stateful: bool
) -> Literal["ignore", "rerun"] | None:
    """The ``on_change`` mode to report, or None when the container is not a widget.

    A callback reruns the script, which is all a client can observe, so it is
    reported as ``rerun``.
    """
    if not stateful:
        return None
    if on_change == "ignore":
        return "ignore"
    return "rerun"


class LayoutsMixin:
    @gather_metrics("container")
    def container(
        self,
        *,
        border: bool | None = None,
        key: Key | None = None,
        width: Width = "stretch",
        height: Height = "content",
        horizontal: bool = False,
        wrap: bool = True,
        horizontal_alignment: HorizontalAlignment = "left",
        vertical_alignment: VerticalAlignment = "top",
        gap: Gap | None = "small",
        autoscroll: bool | None = None,
        theme: ThemeConfig | None = None,
    ) -> DeltaGenerator:
        """Insert a multi-element container.

        Inserts an invisible container into your app that can be used to hold
        multiple elements. This allows you to, for example, insert multiple
        elements into your app out of order.

        To add elements to the returned container, you can use the ``with``
        notation (preferred) or just call commands directly on the returned
        object. See examples below.

        Parameters
        ----------
        border : bool or None
            Whether to show a border around the container. If ``None`` (default), a
            border is shown if the container is set to a fixed height and not
            shown otherwise.

            For a titled panel, use ``st.card`` instead.

        key : str or None
            An optional string to give this element a stable identity. If
            this is ``None`` (default), the element's identity will be
            determined based on the values of the other parameters.

            Additionally, if ``key`` is provided, it will be used as a
            CSS class name prefixed with ``st-key-``.

        width : "stretch", "content", or int
            The width of the container. This can be one of the following:

            - ``"stretch"`` (default): The width of the container matches the
              width of the parent container.
            - ``"content"``: The width of the container matches the width of
              its content.
            - An integer specifying the width in pixels: The container has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the container matches the width
              of the parent container.

        height : "content", "stretch", or int
            The height of the container. This can be one of the following:

            - ``"content"`` (default): The height of the container matches the
              height of its content.
            - ``"stretch"``: The height of the container matches the height of
              its content or the height of the parent container, whichever is
              larger. In a horizontal container, the parent is the row. If the
              container is not in a parent container, the height of the
              container matches the height of its content.
            - An integer specifying the height in pixels: The container has a
              fixed height. If the content is larger than the specified
              height, scrolling is enabled.

            .. note::
                Use scrolling containers sparingly. If you use scrolling
                containers, avoid heights that exceed 500 pixels. Otherwise,
                the scroll surface of the container might cover the majority of
                the screen on mobile devices, which makes it hard to scroll the
                rest of the app.

        horizontal : bool
            Whether to use horizontal flexbox layout. If this is ``False``
            (default), the container's elements are laid out vertically. If
            this is ``True``, the container's elements are laid out
            horizontally and, by default, wrap onto additional rows if they
            don't fit within the container's width. Use ``wrap`` to instead
            keep the elements in a single, horizontally scrolling row.

        wrap : bool
            Whether the elements in a horizontal container can wrap onto
            additional rows. This only applies when ``horizontal`` is ``True``.
            This can be one of the following:

            - ``True`` (default): The elements wrap onto additional rows when
              they don't fit within the container's width.
            - ``False``: The elements stay in a single row. If they don't fit
              within the container's width, the container scrolls horizontally
              instead of wrapping.

            Setting ``wrap=False`` with ``horizontal=False`` raises an
            exception, since there is no horizontal row of elements to keep in a
            single, scrolling row.

        horizontal_alignment : "left", "center", "right", or "distribute"
            The horizontal alignment of the elements inside the container. This
            can be one of the following:

            - ``"left"`` (default): Elements are aligned to the left side of
              the container.
            - ``"center"``: Elements are horizontally centered inside the
              container.
            - ``"right"``: Elements are aligned to the right side of the
              container.
            - ``"distribute"``: Elements are distributed evenly in the
              container. This increases the horizontal gap between elements to
              fill the width of the container. A standalone element is aligned
              to the left.

              When ``horizontal`` is ``False``, ``"distribute"`` aligns the
              elements the same as ``"left"``.

        vertical_alignment : "top", "center", "bottom", or "distribute"
            The vertical alignment of the elements inside the container. This
            can be one of the following:

            - ``"top"`` (default): Elements are aligned to the top of the
              container.
            - ``"center"``: Elements are vertically centered inside the
              container.
            - ``"bottom"``: Elements are aligned to the bottom of the
              container.
            - ``"distribute"``: Elements are distributed evenly in the
              container. This increases the vertical gap between elements to
              fill the height of the container. A standalone element is aligned
              to the top.

              When ``horizontal`` is ``True``, ``"distribute"`` stretches
              each element to the height of its row. Elements that fill their
              space, like bordered containers and bordered metrics, visibly
              stretch. Other elements keep their height and sit at the top of
              the row.

        gap : "xxsmall", "xsmall", "small", "medium", "large", "xlarge", "xxlarge", int, or None
            The minimum gap size between the elements inside the container.
            This can be one of the following:

            - ``"xxsmall"``: 0.25rem gap between the elements.
            - ``"xsmall"``: 0.5rem gap between the elements.
            - ``"small"`` (default): 1rem gap between the elements.
            - ``"medium"``: 2rem gap between the elements.
            - ``"large"``: 4rem gap between the elements.
            - ``"xlarge"``: 6rem gap between the elements.
            - ``"xxlarge"``: 8rem gap between the elements.
            - A non-negative integer specifying the gap in pixels. For
              example, ``gap=20`` sets a 20-pixel gap.
            - ``None``: No gap between the elements.

            The rem unit is relative to the ``theme.baseFontSize``
            configuration option.

            The minimum gap applies to both the vertical and horizontal gaps
            between the elements. Elements may have larger gaps in one
            direction if you use a distributed horizontal alignment or fixed
            height.

        autoscroll : bool or None
            Whether to automatically scroll to the bottom when new content is
            added. This only has an effect when the container has a fixed
            height (scrolling enabled). If this is ``None`` (default),
            auto-scroll is enabled when the container has a fixed height and
            contains |st.chat_message|_ elements. If this is ``True``,
            auto-scroll is always enabled for containers with fixed height.
            If this is ``False``, auto-scroll is always disabled.

            .. |st.chat_message| replace:: ``st.chat_message``
            .. _st.chat_message: https://docs.streamlit.io/develop/api-reference/chat/st.chat_message

        theme : dict or None
            A partial theme for this container and everything inside it.
            Without ``base``, keys you omit inherit from the enclosing theme,
            except for colors recalculated as described below. ``None``
            (default) and ``{}`` leave the enclosing theme unchanged. This
            differs from the ``theme`` parameter of charts, where
            ``None`` turns off Streamlit's theme. A chart with
            ``theme="streamlit"`` inside a themed container uses the
            container's theme.

            Keys are the ``snake_case`` equivalents of the ``[theme]`` options
            in ``config.toml`` (``primary_color`` for ``primaryColor``): colors
            such as ``primary_color``, ``background_color``,
            ``secondary_background_color``, and ``text_color``; link, code,
            border, and dataframe colors; ``base_radius`` and
            ``button_radius``; ``link_underline``; and ``show_widget_border``.
            Chart palettes are lists or tuples of colors.
            ``chart_categorical_colors`` takes one or more colors, which
            repeat when a chart has more series than colors. Plotly charts use
            only the first 10. ``chart_sequential_colors`` and
            ``chart_diverging_colors`` take exactly 10 colors each. Fonts,
            font sizes, and ``sidebar`` aren't supported and raise an error.
            See ``streamlit.typing.ThemeConfig`` for the full list.

            Set ``base`` to ``"light"`` or ``"dark"`` to start from the page's theme for
            that mode instead of the enclosing theme. If the app has no theme for that
            mode, the container uses Streamlit's built-in theme for it and keeps only
            the app's radius, widget border, and link underline settings. Without
            ``base``, the enclosing theme's surface selects the mode. The ``light`` and
            ``dark`` keys hold values that apply only in that mode and override the
            top-level values. The container always keeps the enclosing theme's fonts.

            Colors, including each color in a chart palette, are hex strings with
            a leading ``#``, or ``rgb()``, ``rgba()``, ``hsl()``, or ``hsla()``
            with comma-separated values. Radii are ``"none"``,
            ``"small"``, ``"medium"``, ``"large"``, ``"full"``, or a non-negative number
            with a ``px`` or ``rem`` unit, such as ``"8px"``.

            Setting a background, secondary background, or primary color also
            recalculates borders and the code-block and dataframe-header fills, unless
            you set those colors too. The container paints its own background only when
            it sets ``background_color`` or ``base``. Make sure the colors you choose
            have enough contrast. A background doesn't add padding, so use
            ``border=True`` for an inset card. Dialogs and toasts aren't scoped.

        Examples
        --------
        **Example 1: Inserting elements using ``with`` notation**

        You can use the ``with`` statement to insert any element into a
        container.

        >>> import streamlit as st
        >>>
        >>> with st.container():
        ...     st.write("This is inside the container")
        ...
        ...     # You can call any Streamlit command, including custom components:
        ...     st.bar_chart(np.random.randn(50, 3))
        >>>
        >>> st.write("This is outside the container")

        .. output::
            https://doc-container1.streamlit.app/
            height: 520px

        **Example 2: Inserting elements out of order**

        When you create a container, its position in the app remains fixed and
        you can add elements to it at any time. This allows you to insert
        elements out of order in your app. You can also write to the container
        by calling commands directly on the container object.

        >>> import streamlit as st
        >>>
        >>> container = st.container(border=True)
        >>> container.write("This is inside the container")
        >>> st.write("This is outside the container")
        >>>
        >>> container.write("This is inside too")

        .. output::
            https://doc-container2.streamlit.app/
            height: 300px

        **Example 3: Grid layout with columns and containers**

        You can create a grid with a fixed number of elements per row by using
        columns and containers.

        >>> import streamlit as st
        >>>
        >>> row1 = st.columns(3)
        >>> row2 = st.columns(3)
        >>>
        >>> for col in row1 + row2:
        >>>     tile = col.container(height=120)
        >>>     tile.title(":balloon:")

        .. output::
            https://doc-container3.streamlit.app/
            height: 350px

        **Example 4: Vertically scrolling container**

        You can create a vertically scrolling container by setting a fixed
        height.

        >>> import streamlit as st
        >>>
        >>> long_text = "Lorem ipsum. " * 1000
        >>>
        >>> with st.container(height=300):
        >>>     st.markdown(long_text)

        .. output::
            https://doc-container4.streamlit.app/
            height: 400px

        **Example 5: Horizontal container**

        You can create a row of widgets using a horizontal container. Use
        ``horizontal_alignment`` to specify the alignment of the elements.

        >>> import streamlit as st
        >>>
        >>> flex = st.container(horizontal=True, horizontal_alignment="right")
        >>>
        >>> for card in range(3):
        >>>     flex.button(f"Button {card + 1}")

        .. output::
            https://doc-container5.streamlit.app/
            height: 250px

        **Example 6: No-wrap horizontal container (toolbar)**

        Use ``wrap=False`` to keep a horizontal container's elements in a single
        row. When the elements don't fit, the container scrolls horizontally
        instead of wrapping onto additional rows.

        >>> import streamlit as st
        >>>
        >>> with st.container(horizontal=True, wrap=False):
        ...     for label in ("Edit", "Duplicate", "Archive", "Delete"):
        ...         st.button(label)

        .. output::
            https://doc-container6.streamlit.app/
            height: 200px

        **Example 7: Container with its own theme**

        Use ``theme`` to change the colors of a container and everything
        inside it. The rest of the app keeps the page theme.

        >>> import streamlit as st
        >>>
        >>> with st.container(
        ...     border=True,
        ...     theme={"base": "dark", "primary_color": "#15803D"},
        ... ):
        ...     st.write("This container is dark.")
        ...     st.button("Primary", type="primary")
        >>>
        >>> st.button("Outside", type="primary")

        **Example 8: Container with its own chart colors**

        Use the ``chart_*_colors`` keys to give the charts in a container their
        own palette. Charts outside the container keep the page palette.

        >>> import pandas as pd
        >>> import streamlit as st
        >>>
        >>> df = pd.DataFrame({"a": [1, 3, 2], "b": [2, 1, 3], "c": [3, 2, 1]})
        >>>
        >>> with st.container(
        ...     theme={"chart_categorical_colors": ["#15803D", "#F59E0B", "#7C3AED"]}
        ... ):
        ...     st.line_chart(df)
        >>>
        >>> st.line_chart(df)

        """
        key = to_key(key)
        block_proto = BlockProto()
        block_proto.allow_empty = False
        block_proto.flex_container.border = border or False
        block_proto.flex_container.gap_config.CopyFrom(get_gap_config(gap))

        validate_horizontal_alignment(horizontal_alignment)
        validate_vertical_alignment(vertical_alignment)
        if wrap is False and not horizontal:
            raise StreamlitIncompatibleParametersError(
                "wrap=False",
                "horizontal=False",
                explanation=(
                    "A vertical container has no horizontal row of elements to "
                    "keep in a single, scrolling row. Set `horizontal=True` to "
                    "use `wrap=False`, or remove the `wrap` argument."
                ),
            )
        if horizontal:
            # `wrap=True` (default) keeps the default horizontal behavior of
            # wrapping onto additional rows. `wrap=False` keeps the elements in
            # a single, horizontally scrollable row.
            block_proto.flex_container.wrap = wrap
            block_proto.flex_container.direction = (
                BlockProto.FlexContainer.Direction.HORIZONTAL
            )
            block_proto.flex_container.justify = get_justify(horizontal_alignment)
            block_proto.flex_container.align = get_align(vertical_alignment)
        else:
            block_proto.flex_container.wrap = False
            block_proto.flex_container.direction = (
                BlockProto.FlexContainer.Direction.VERTICAL
            )
            block_proto.flex_container.justify = get_justify(vertical_alignment)
            block_proto.flex_container.align = get_align(horizontal_alignment)

        validate_width(width, allow_content=True)
        block_proto.width_config.CopyFrom(get_width_config(width))

        if isinstance(height, int) or border:
            block_proto.allow_empty = True

        if border is not None:
            block_proto.flex_container.border = border
        elif isinstance(height, int):
            block_proto.flex_container.border = True
        else:
            block_proto.flex_container.border = False

        validate_height(height, allow_content=True)
        block_proto.height_config.CopyFrom(get_height_config(height))

        # Serialize before registering the key, so an invalid theme doesn't leave the
        # key registered. Always set, even when empty, so adding or removing a theme
        # on a rerun doesn't remount the container's contents.
        block_proto.theme.CopyFrom(serialize_theme_override(theme))

        if key:
            # At the moment, the ID is only used for extracting the
            # key on the frontend and setting it as CSS class.
            # There are plans to use the ID for other container features
            # in the future. This might require including more container
            # parameters in the ID calculation.
            block_proto.id = compute_and_register_element_id(
                "container", user_key=key, dg=None, key_as_main_identity=False
            )

        if autoscroll is not None:
            block_proto.autoscroll = autoscroll

        return self.dg._block(
            block_proto,
            agent_props=agent_spec.block(
                # `border` and `theme` are styling and `horizontal` is layout
                # direction; a non-visual client can use none of them.
                "container",
                key=key,
            ),
        )

    # Type checkers see a fixed-length tuple for literal counts 1-6 and for
    # width tuples of length 1-6, so they length-check
    # `left, right = st.columns(2)` and `left, right = st.columns((1, 2))`.
    # Every other spec, including any list of widths, is a list. Runtime
    # always returns a list.
    #
    # Each literal count is also an int, and each width tuple is also a
    # sequence, so these overloads overlap the list fallback. The ignores
    # tell mypy that overlap is intentional.
    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: Literal[1],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[DeltaGenerator]: ...

    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: Literal[2],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[DeltaGenerator, DeltaGenerator]: ...

    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: Literal[3],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[DeltaGenerator, DeltaGenerator, DeltaGenerator]: ...

    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: Literal[4],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[DeltaGenerator, DeltaGenerator, DeltaGenerator, DeltaGenerator]: ...

    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: Literal[5],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
    ]: ...

    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: Literal[6],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
    ]: ...

    # Width tuples of length 1-6.
    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: tuple[int | float],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[DeltaGenerator]: ...

    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: tuple[int | float, int | float],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[DeltaGenerator, DeltaGenerator]: ...

    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: tuple[int | float, int | float, int | float],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[DeltaGenerator, DeltaGenerator, DeltaGenerator]: ...

    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: tuple[int | float, int | float, int | float, int | float],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[DeltaGenerator, DeltaGenerator, DeltaGenerator, DeltaGenerator]: ...

    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: tuple[int | float, int | float, int | float, int | float, int | float],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
    ]: ...

    @overload
    def columns(  # type: ignore[overload-overlap]
        self,
        spec: tuple[
            int | float,
            int | float,
            int | float,
            int | float,
            int | float,
            int | float,
        ],
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> tuple[
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
        DeltaGenerator,
    ]: ...

    @overload
    def columns(
        self,
        spec: SpecType,
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> list[DeltaGenerator]: ...

    # mypy and ty require the implementation return to be a supertype of
    # every overload. Sequence covers the tuple overloads and the list
    # fallback. Callers see the overloads above. Runtime always returns a list.
    @gather_metrics("columns")
    def columns(
        self,
        spec: SpecType,
        *,
        gap: Gap | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        divider: bool = False,
        width: WidthWithoutContent = "stretch",
        wrap: bool = True,
    ) -> Sequence[DeltaGenerator]:
        """Insert containers laid out as side-by-side columns.

        Inserts a number of multi-element containers laid out side-by-side and
        returns a list of container objects.

        To add elements to the returned containers, you can use the ``with`` notation
        (preferred) or just call methods directly on the returned object. See
        examples below.

        .. note::
            To follow best design practices and maintain a good appearance on
            all screen sizes, don't nest columns more than once.

        Parameters
        ----------
        spec : int or Iterable of numbers
            Controls the number and width of columns to insert. Can be one of:

            - An integer that specifies the number of columns. All columns have equal
              width in this case.
            - An Iterable of numbers (int or float) that specify the relative width of
              each column. E.g. ``[0.7, 0.3]`` creates two columns where the first
              one takes up 70% of the available with and the second one takes up 30%.
              Or ``[1, 2, 3]`` creates three columns where the second one is two times
              the width of the first one, and the third one is three times that width.

        gap : "xxsmall", "xsmall", "small", "medium", "large", "xlarge", "xxlarge", int, or None
            The size of the gap between the columns. This can be one of the
            following:

            - ``"xxsmall"``: 0.25rem gap between the columns.
            - ``"xsmall"``: 0.5rem gap between the columns.
            - ``"small"`` (default): 1rem gap between the columns.
            - ``"medium"``: 2rem gap between the columns.
            - ``"large"``: 4rem gap between the columns.
            - ``"xlarge"``: 6rem gap between the columns.
            - ``"xxlarge"``: 8rem gap between the columns.
            - A non-negative integer specifying the gap in pixels. For
              example, ``gap=20`` sets a 20-pixel gap.
            - ``None``: No gap between the columns.

            The rem unit is relative to the ``theme.baseFontSize``
            configuration option.

        vertical_alignment : "top", "center", or "bottom"
            The vertical alignment of the content inside the columns. The
            default is ``"top"``.

        border : bool
            Whether to show a border around the column containers. If this is
            ``False`` (default), no border is shown. If this is ``True``, a
            border is shown around each column. For a titled panel in a
            column, use ``st.card`` inside it, and pass ``border=False`` to
            the card if the columns have borders.

        divider : bool
            Whether to show a vertical line between adjacent columns. If this
            is ``False`` (default), no lines are shown. If this is ``True``, a
            line in the theme's border color is shown between adjacent
            columns. The lines are hidden when the columns stack: on a narrow
            screen when ``wrap=True``, and in print when the row contains a
            chart, dataframe, or table. You can combine ``divider`` with
            ``border``. Unlike ``divider`` in ``st.header``, this parameter
            only accepts a boolean, and the line always uses the border color.

        width : "stretch" or int
            The width of the column group. This can be one of the following:

            - ``"stretch"`` (default): The width of the column group matches the
              width of the parent container.
            - An integer specifying the width in pixels: The column group has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the column group matches the
              width of the parent container.

        wrap : bool
            Whether columns may stack vertically on narrow viewports. If this
            is ``True`` (default), columns stack when the viewport is at most
            ``640px`` wide. If this is ``False``, stacking is disabled and
            columns stay in a single row. Columns shrink until a usable
            minimum width, then the column group scrolls horizontally instead
            of overflowing the page.

        Returns
        -------
        list of containers
            A list of container objects.

            Type checkers see a fixed-length tuple in either of these cases:

            - ``spec`` is an integer literal from ``1`` to ``6``, or a
              variable whose type is still that literal.
            - ``spec`` is a tuple of 1 to 6 numbers (``int`` or ``float``),
              or a variable with that fixed-length tuple type.

            Type checkers then report mismatched unpacking, such as
            ``a, b = st.columns(3)`` or ``a, b = st.columns((1, 2, 3))``.
            Every other ``spec`` is a list, including a non-literal integer,
            a list of widths, and a tuple longer than 6 or of unknown length.
            Streamlit always returns a list, so tuple-only operations are not
            valid. To annotate a variable or parameter that holds columns from
            any ``spec``, use ``Sequence[DeltaGenerator]``.

        Examples
        --------
        **Example 1: Use context management**

        You can use the ``with`` statement to insert any element into a column:

        >>> import streamlit as st
        >>>
        >>> col1, col2, col3 = st.columns(3)
        >>>
        >>> with col1:
        ...     st.header("A cat")
        ...     st.image("https://static.streamlit.io/examples/cat.jpg")
        >>>
        >>> with col2:
        ...     st.header("A dog")
        ...     st.image("https://static.streamlit.io/examples/dog.jpg")
        >>>
        >>> with col3:
        ...     st.header("An owl")
        ...     st.image("https://static.streamlit.io/examples/owl.jpg")

        .. output::
            https://doc-columns1.streamlit.app/
            height: 620px


        **Example 2: Use commands as container methods**

        You can just call methods directly on the returned objects:

        >>> import streamlit as st
        >>> from numpy.random import default_rng as rng
        >>>
        >>> df = rng(0).standard_normal((10, 1))
        >>> col1, col2 = st.columns([3, 1])
        >>>
        >>> col1.subheader("A wide column with a chart")
        >>> col1.line_chart(df)
        >>>
        >>> col2.subheader("A narrow column with the data")
        >>> col2.write(df)

        .. output::
            https://doc-columns2.streamlit.app/
            height: 550px

        **Example 3: Align widgets**

        Use ``vertical_alignment="bottom"`` to align widgets.

        >>> import streamlit as st
        >>>
        >>> left, middle, right = st.columns(3, vertical_alignment="bottom")
        >>>
        >>> left.text_input("Write something")
        >>> middle.button("Click me", width="stretch")
        >>> right.checkbox("Check me")

        .. output::
            https://doc-columns-bottom-widgets.streamlit.app/
            height: 200px

        **Example 4: Use vertical alignment to create grids**

        Adjust vertical alignment to customize your grid layouts.

        >>> import streamlit as st
        >>>
        >>> vertical_alignment = st.selectbox(
        >>>     "Vertical alignment", ["top", "center", "bottom"], index=2
        >>> )
        >>>
        >>> left, middle, right = st.columns(3, vertical_alignment=vertical_alignment)
        >>> left.image("https://static.streamlit.io/examples/cat.jpg")
        >>> middle.image("https://static.streamlit.io/examples/dog.jpg")
        >>> right.image("https://static.streamlit.io/examples/owl.jpg")

        .. output::
            https://doc-columns-vertical-alignment.streamlit.app/
            height: 600px

        **Example 5: Add borders**

        Add borders to your columns instead of nested containers for consistent
        heights.

        >>> import streamlit as st
        >>>
        >>> left, middle, right = st.columns(3, border=True)
        >>>
        >>> left.markdown("Lorem ipsum " * 10)
        >>> middle.markdown("Lorem ipsum " * 5)
        >>> right.markdown("Lorem ipsum ")

        .. output::
            https://doc-columns-borders.streamlit.app/
            height: 250px

        **Example 6: Add vertical dividers**

        Show vertical lines between columns without a border around each one.

        >>> import streamlit as st
        >>>
        >>> left, middle, right = st.columns(3, divider=True)
        >>> left.metric("Users", "1.2k")
        >>> middle.metric("Revenue", "$1.2M")
        >>> right.metric("Conversion", "3.4%")

        **Example 7: Disable wrapping for a thumbnail row**

        Use ``wrap=False`` to keep columns in one row and scroll horizontally
        when they do not fit.

        >>> import streamlit as st
        >>>
        >>> images = [
        ...     "https://static.streamlit.io/examples/cat.jpg",
        ...     "https://static.streamlit.io/examples/dog.jpg",
        ...     "https://static.streamlit.io/examples/owl.jpg",
        ...     "https://static.streamlit.io/examples/cat.jpg",
        ...     "https://static.streamlit.io/examples/dog.jpg",
        ...     "https://static.streamlit.io/examples/owl.jpg",
        ... ]
        >>> thumbnail_columns = st.columns(6, gap="xsmall", wrap=False)
        >>> for column, image in zip(thumbnail_columns, images):
        ...     column.image(image)

        .. output::
            https://doc-columns-wrap-false.streamlit.app/
            height: 250px

        """
        # Check `int` before `Integral` so ty can narrow `SpecType` (`int` is not
        # treated as `numbers.Integral`). numpy integers (e.g. np.int64) are
        # Integral but not int.
        if isinstance(spec, int):
            # If the user provided a single number, expand into equal weights.
            # E.g. (1,) * 3 => (1, 1, 1)
            # NOTE: A negative/zero spec will expand into an empty tuple.
            weights: Sequence[int | float] = (1,) * spec
        elif isinstance(spec, Integral):
            weights = (1,) * int(spec)
        else:
            weights = spec

        try:
            invalid_spec = len(weights) == 0 or any(weight <= 0 for weight in weights)
        except TypeError as ex:
            raise StreamlitInvalidParameterTypeError(
                "spec",
                type(spec).__name__,
                ["int", "sequence of numbers"],
            ) from ex

        if invalid_spec:
            raise StreamlitInvalidColumnSpecError()

        validate_wrap(wrap)
        validate_bool_arg("divider", divider)

        vertical_alignment_mapping: dict[
            str, BlockProto.Column.VerticalAlignment.ValueType
        ] = {
            "top": BlockProto.Column.VerticalAlignment.TOP,
            "center": BlockProto.Column.VerticalAlignment.CENTER,
            "bottom": BlockProto.Column.VerticalAlignment.BOTTOM,
        }

        if vertical_alignment not in vertical_alignment_mapping:
            raise StreamlitValueError(
                "vertical_alignment",
                [f"'{alignment}'" for alignment in vertical_alignment_mapping],
                detail=f"Got {vertical_alignment!r}.",
            )

        gap_config = get_gap_config(gap)

        def column_proto(normalized_weight: float) -> BlockProto:
            col_proto = BlockProto()
            col_proto.column.weight = normalized_weight
            col_proto.column.gap_config.CopyFrom(gap_config)
            col_proto.column.vertical_alignment = vertical_alignment_mapping[
                vertical_alignment
            ]
            col_proto.column.show_border = border
            col_proto.column.show_divider = divider
            col_proto.allow_empty = True
            return col_proto

        block_proto = BlockProto()
        block_proto.flex_container.direction = (
            BlockProto.FlexContainer.Direction.HORIZONTAL
        )
        block_proto.flex_container.wrap = wrap
        block_proto.flex_container.gap_config.CopyFrom(gap_config)
        block_proto.flex_container.scale = 1
        block_proto.flex_container.align = BlockProto.FlexContainer.Align.STRETCH

        validate_width(width=width)
        block_proto.width_config.CopyFrom(get_width_config(width=width))

        # st.columns and st.container both emit a FlexContainer, so the
        # difference between "a row of columns" and "a horizontal container" is
        # only knowable here.
        # `spec` is widths, which is the same stretch-ratio information the
        # columns themselves leave out.
        row = self.dg._block(block_proto, agent_props=agent_spec.block("columns"))
        total_weight = sum(weights)
        return [
            # A column's share of the row is a stretch ratio, so it stays out of
            # the description; what a non-visual client needs from a row of
            # columns is the grouping, which the nesting already gives it.
            row._block(
                column_proto(w / total_weight),
                agent_props=agent_spec.block("column"),
            )
            for w in weights
        ]

    @gather_metrics("grid")
    def grid(
        self,
        columns: Literal["auto"] | int = "auto",
        *,
        min_column_width: Literal["auto"] | int = "auto",
        wrap: bool = True,
        gap: Gap | tuple[Gap | None, Gap | None] | list[Gap | None] | None = "small",
        vertical_alignment: Literal["top", "center", "bottom"] = "top",
        border: bool = False,
        row_height: Literal["content"] | int = "content",
        width: WidthWithoutContent = "stretch",
        height: Height = "content",
        key: Key | None = None,
        dense: bool = False,
    ) -> GridContainer:
        r"""Insert a responsive grid container.

        Inserts a grid for repeated cards, metric walls, galleries, and
        dashboard panels. Direct children become cells and reflow with the
        available width. Use ``st.columns`` for a known side-by-side split
        and ``st.container(horizontal=True)`` for natural-width toolbars.

        To add elements to the returned container, use the ``with`` notation
        (preferred) or call commands on the returned object. Group multiple
        elements or span tracks with ``grid.cell()``.

        ``st.empty()`` as a direct child reserves a cell. Later writes replace
        that cell and do not insert a new one. A heading inside the grid also
        takes a cell, so keep section headings outside the grid.

        Parameters
        ----------
        columns : "auto" or int
            Number of equal-width columns. This can be one of the following:

            - ``"auto"`` (default): Fit as many columns as the container
              allows, using ``min_column_width``. Automatic layouts are
              also capped at 24 columns.
            - An integer from 1 to 24: Maximum column count. With
              ``wrap=True`` (default), the grid wraps to fewer columns
              when cells would fall below ``min_column_width``. With
              ``wrap=False``, this count is kept at every width. For
              example, ``st.grid(4)`` shows three columns on the default
              centered layout because four would be narrower than
              ``min_column_width``.

        min_column_width : "auto" or int
            The minimum width of each column before the grid wraps to fewer
            columns. This can be one of the following:

            - ``"auto"`` (default): A theme-based width of about 200 pixels.
            - An integer: A width in pixels.

            Cell border and padding sit inside this width. With
            ``wrap=True``, the grid drops a column before cells would be
            narrower than this width; once one column remains, it uses the
            container width and may be narrower. With ``wrap=False``,
            cells shrink to this width and the grid then scrolls
            horizontally.

        wrap : bool
            Whether the number of columns can decrease as the container
            gets narrower. This can be one of the following:

            - ``True`` (default): The grid uses fewer columns when cells
              would become narrower than ``min_column_width``.
            - ``False``: The grid keeps the declared number of columns
              and scrolls horizontally instead.

            Setting ``wrap=False`` with ``columns="auto"`` raises an
            exception, because there is no declared column count to
            keep.

        gap : "xxsmall", "xsmall", "small", "medium", "large", "xlarge", "xxlarge", int, tuple, list, or None
            The size of the gap between cells. Pass one value to use the
            same gap between rows and columns, or a 2-tuple or 2-list
            ``(row_gap, column_gap)`` to set them separately. Each value can
            be one of the following:

            - ``"xxsmall"``: 0.25rem gap between the cells.
            - ``"xsmall"``: 0.5rem gap between the cells.
            - ``"small"`` (default): 1rem gap between the cells.
            - ``"medium"``: 2rem gap between the cells.
            - ``"large"``: 4rem gap between the cells.
            - ``"xlarge"``: 6rem gap between the cells.
            - ``"xxlarge"``: 8rem gap between the cells.
            - A non-negative integer specifying the gap in pixels. For
              example, ``gap=20`` sets a 20-pixel gap.
            - ``None``: No gap between the cells.

            The rem unit is relative to the ``theme.baseFontSize``
            configuration option.

        vertical_alignment : "top", "center", or "bottom"
            Vertical alignment of content inside the cell. The cell frame
            still fills the row. This can be one of the following:

            - ``"top"`` (default): Align content to the top of the cell.
            - ``"center"``: Center content vertically in the cell.
            - ``"bottom"``: Align content to the bottom of the cell.

        border : bool
            Whether to show a border around each cell. If this is
            ``False`` (default), no border is shown. If this is ``True``,
            a border is shown around each cell.

            .. note::
                Use cell borders with caution. Prefer an element's own
                border when it has one. For example, use
                ``st.metric(..., border=True)`` instead of a bordered grid so
                the metric's sparkline chart can extend to the edges of the
                border. Never combine cell borders with elements that have
                their own border, because this creates double borders. For a
                titled panel in a cell, use ``st.card``, and pass
                ``border=False`` to it if the grid has cell borders.

        row_height : "content" or int
            The height of each row. This can be one of the following:

            - ``"content"`` (default): Each row is as tall as its
              tallest cell. An element or container with
              ``height="stretch"`` fills the row, either as a direct
              child of the grid or inside ``grid.cell()``. A stretch
              chart or dataframe is at least its default height.
            - A positive integer: Every row is that many pixels.
              Content that is taller scrolls inside the cell. Content
              does not stretch automatically. Pass ``height="stretch"``
              to a chart or dataframe to fill the cell, either as a
              direct child of the grid or inside ``grid.cell()``.

        width : "stretch" or int
            The width of the grid. This can be one of the following:

            - ``"stretch"`` (default): The width of the grid matches the
              width of the parent container.
            - An integer specifying the width in pixels: The grid has a
              fixed width. If the specified width is greater than the
              width of the parent container, the width of the grid
              matches the width of the parent container.

        height : "content", "stretch", or int
            The height of the grid. This can be one of the following:

            - ``"content"`` (default): The height of the grid matches the
              height of its content.
            - ``"stretch"``: The height of the grid matches the height of
              its content or the height of the parent container,
              whichever is larger. If the grid is not in a parent
              container, the height of the grid matches the height of
              its content.
            - An integer specifying the height in pixels: The grid has a
              fixed height. If the content is larger than the specified
              height, scrolling is enabled.

        key : str, int, or None
            An optional string or integer to give this element a stable
            identity. If this is ``None`` (default), the element's identity
            will be determined based on the values of the other parameters.

            Additionally, if ``key`` is provided, it will be used as a
            CSS class name prefixed with ``st-key-``.

        dense : bool
            Whether later cells can backfill holes left by spanning cells.
            If this is ``False`` (default), cells keep source order. If
            this is ``True``, later cells can appear visually ahead of
            earlier ones. That can hurt accessibility, because keyboard
            and screen-reader order stay in source order.

        Returns
        -------
        GridContainer
            A container that supports ``with`` notation or method
            calls. It also has a ``cell()`` method for grouping
            elements and spanning columns or rows.

        Examples
        --------
        **Example 1: Metric cards**

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            metrics = [
                ("Revenue", "$1.2M", "+8%"),
                ("Pipeline", "$4.8M", "+12%"),
                ("Conversion", "12.4%", "+1.1%"),
                ("Retention", "96%", "-0.4%"),
            ]
            grid = st.grid(4)
            for label, value, delta in metrics:
                grid.metric(label, value, delta, border=True)

        .. output::
            https://doc-grid1.streamlit.app/
            height: 220px

        **Example 2: Full-width cell**

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            grid = st.grid("auto", min_column_width=220)
            with grid.cell(column_span="all"):
                st.markdown("**Featured**")
            grid.markdown("Card")

        .. output::
            https://doc-grid2.streamlit.app/
            height: 200px

        **Example 3: Fixed column count (no wrap)**

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st
            from numpy.random import default_rng as rng

            df = rng(0).standard_normal((20, 3))
            grid = st.grid(3, wrap=False, border=True)
            grid.line_chart(df, height=220)
            grid.bar_chart(df, height=220)
            grid.dataframe(df, height=220)

        .. output::
            https://doc-grid3.streamlit.app/
            height: 300px

        """
        validate_wrap(wrap)
        validate_bool_arg("border", border)
        validate_bool_arg("dense", dense)

        if isinstance(columns, str) and columns == "auto":
            validated_columns: Literal["auto"] | int = "auto"
        elif isinstance(columns, str):  # type: ignore[unreachable]
            raise StreamlitValueError(
                "columns",
                ['"auto"', "an integer from 1 to 24"],
                detail=f"Got {columns!r}.",
            )
        elif not is_int(columns):
            raise StreamlitInvalidParameterTypeError(
                "columns",
                type(columns).__name__,
                ["int", '"auto"'],
            )
        elif not _GRID_COLUMNS_MIN <= columns <= _GRID_COLUMNS_MAX:
            raise StreamlitValueOutOfRangeError(
                "columns", columns, _GRID_COLUMNS_MIN, _GRID_COLUMNS_MAX
            )
        else:
            validated_columns = columns

        if validated_columns == "auto" and wrap is False:
            raise StreamlitIncompatibleParametersError(
                'columns="auto"',
                "wrap=False",
                explanation=(
                    "`wrap=False` requires an explicit column count. "
                    "Pass an integer, such as `st.grid(3, wrap=False)`."
                ),
            )

        if isinstance(min_column_width, str) and min_column_width == "auto":
            validated_min_column_width: Literal["auto"] | int = "auto"
        elif isinstance(min_column_width, str):  # type: ignore[unreachable]
            raise StreamlitValueError(
                "min_column_width",
                ['"auto"', "a positive integer"],
                detail=f"Got {min_column_width!r}.",
            )
        elif not is_int(min_column_width):
            raise StreamlitInvalidParameterTypeError(
                "min_column_width",
                type(min_column_width).__name__,
                ["int", '"auto"'],
            )
        elif min_column_width < 1:
            raise StreamlitValueError(
                "min_column_width",
                ['"auto"', "a positive integer"],
                detail=f"Got {min_column_width!r}.",
            )
        else:
            validate_uint32_max("min_column_width", min_column_width)
            validated_min_column_width = min_column_width

        if isinstance(gap, (tuple, list)):
            if len(gap) != 2:
                raise StreamlitValueError(
                    "gap",
                    ["a gap size", "a 2-tuple or 2-list of (row_gap, column_gap)"],
                    detail=f"Got a sequence with {len(gap)} elements.",
                )
            row_gap, col_gap = gap
            row_gap_detail: str | None = f"Got {row_gap!r} for the row gap in `gap`."
            col_gap_detail: str | None = f"Got {col_gap!r} for the column gap in `gap`."
        else:
            row_gap = col_gap = gap
            row_gap_detail = None
            col_gap_detail = None

        valid_alignments = ["top", "center", "bottom"]
        if vertical_alignment not in valid_alignments:
            raise StreamlitValueError(
                "vertical_alignment",
                [f"'{alignment}'" for alignment in valid_alignments],
                detail=f"Got {vertical_alignment!r}.",
            )

        if isinstance(row_height, str) and row_height == "content":
            validated_row_height: Literal["content"] | int = row_height
        elif isinstance(row_height, str):  # type: ignore[unreachable]
            raise StreamlitValueError(
                "row_height",
                ['"content"', "a positive integer"],
                detail=f"Got {row_height!r}.",
            )
        elif not is_int(row_height):
            raise StreamlitInvalidParameterTypeError(
                "row_height",
                type(row_height).__name__,
                ["int", '"content"'],
            )
        elif row_height < 1:
            raise StreamlitValueError(
                "row_height",
                ['"content"', "a positive integer"],
                detail=f"Got {row_height!r}.",
            )
        else:
            validate_uint32_max("row_height", row_height)
            validated_row_height = row_height

        validate_width(width=width)
        validate_height(height, allow_content=True)

        block_proto = BlockProto()
        block_proto.allow_empty = True

        grid_container = block_proto.grid_container
        # Absent columns / min_column_width_px means "auto".
        if validated_columns != "auto":
            grid_container.columns = validated_columns
        if validated_min_column_width != "auto":
            grid_container.min_column_width_px = validated_min_column_width

        grid_container.row_gap_config.CopyFrom(
            get_gap_config(row_gap, parameter="gap", detail=row_gap_detail)
        )
        grid_container.column_gap_config.CopyFrom(
            get_gap_config(col_gap, parameter="gap", detail=col_gap_detail)
        )

        alignment_mapping = {
            "top": BlockProto.GridContainer.VerticalAlignment.TOP,
            "center": BlockProto.GridContainer.VerticalAlignment.CENTER,
            "bottom": BlockProto.GridContainer.VerticalAlignment.BOTTOM,
        }
        grid_container.vertical_alignment = alignment_mapping[vertical_alignment]
        grid_container.border = border
        grid_container.wrap = wrap
        grid_container.dense = dense

        if validated_row_height == "content":
            grid_container.row_height_mode = (
                BlockProto.GridContainer.RowHeightMode.CONTENT
            )
        else:
            grid_container.row_height_mode = (
                BlockProto.GridContainer.RowHeightMode.FIXED
            )
            grid_container.row_height_config.pixel_height = validated_row_height

        block_proto.width_config.CopyFrom(get_width_config(width))
        block_proto.height_config.CopyFrom(get_height_config(height))

        maybe_key = to_key(key)
        if maybe_key:
            block_proto.id = compute_and_register_element_id(
                "grid", user_key=maybe_key, dg=None, key_as_main_identity=False
            )

        grid_dg = cast(
            "GridContainer",
            self.dg._block(
                block_proto,
                dg_type=get_dg_singleton_instance().grid_container_cls,
                # Track count, track width, row height, and dense packing only
                # arrange cells on screen. The tree keeps cells in source
                # order, which is what a non-visual client reads.
                agent_props=agent_spec.block("grid", key=maybe_key),
            ),
        )
        grid_dg._declared_columns = validated_columns
        return grid_dg

    @gather_metrics("tabs")
    def tabs(
        self,
        tabs: Sequence[str],
        *,
        width: WidthWithoutContent = "stretch",
        height: Height = "content",
        default: str | None = None,
        key: Key | None = None,
        on_change: Literal["ignore", "rerun"] | WidgetCallback = "ignore",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        bind: BindOption = None,
    ) -> Sequence[TabContainer]:
        r"""Insert containers separated into tabs.

        Inserts a number of multi-element containers as tabs.
        Tabs are a navigational element that allows users to easily
        move between groups of related content.

        To add elements to the returned containers, you can use the ``with`` notation
        (preferred) or just call methods directly on the returned object. See
        the examples below.

        By default, all tab content is computed and sent to the frontend
        regardless of which tab is selected. To enable lazy execution where
        only the selected tab's content runs, use ``on_change="rerun"``,
        pass a callable to ``on_change``, or set ``bind="query-params"``
        (with ``key``). Each tab's ``.open`` property indicates whether it
        is the currently selected tab when state tracking is enabled, letting
        you conditionally render expensive content.

        Parameters
        ----------
        tabs : list of str
            Creates a tab for each string in the list. The first tab is selected
            by default. The string is used as the name of the tab and can
            optionally contain GitHub-flavored Markdown of the following types:
            Bold, Italics, Strikethroughs, Inline Code, Links, and Images.
            Images display like icons, with a max height equal to the font
            height.

            Unsupported Markdown elements are unwrapped so only their children
            (text contents) render. Common block-level Markdown (headings,
            lists, blockquotes) is automatically escaped and displays as
            literal text in labels.

            See the ``body`` parameter of |st.markdown|_ for additional,
            supported Markdown directives.

            .. |st.markdown| replace:: ``st.markdown``
            .. _st.markdown: https://docs.streamlit.io/develop/api-reference/text/st.markdown

        width : "stretch" or int
            The width of the tab container. This can be one of the following:

            - ``"stretch"`` (default): The width of the container matches the
              width of the parent container.
            - An integer specifying the width in pixels: The container has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the container matches the width
              of the parent container.

        height : "content", "stretch", or int
            The height of the tab container. This can be one of the following:

            - ``"content"`` (default): The height of the container matches the
              height of its content.
            - ``"stretch"``: The height of the container matches the height
              of the parent container, and content that overflows scrolls
              inside the active tab panel. In a horizontal container, the
              height of the container matches the height of its row.
              Otherwise, if the container is not in a fixed-height parent,
              the height of the container matches the height of its content.
            - An integer specifying the height in pixels: The container has a
              fixed height. If the content is larger than the specified
              height, scrolling is enabled inside the active tab panel.

            .. note::
                Use scrolling tab panels sparingly. If you use scrolling tab
                panels, avoid heights that exceed 500 pixels. Otherwise, the
                scroll surface of the tab panel might cover the majority of
                the screen on mobile devices, which makes it hard to scroll the
                rest of the app.

        default : str or None
            The default tab to select. If this is ``None`` (default), the first
            tab is selected. If this is a string, it must be one of the tab
            labels. If two tabs have the same label as ``default``, the first
            one is selected.

        key : str, int, or None
            An optional string or integer to use as the unique key for
            the widget. If this is ``None`` (default), a key will be
            generated for the widget based on the values of the other
            parameters. No two widgets may have the same key.

            When ``on_change`` is set to ``"rerun"`` or a callable, or when
            ``bind="query-params"`` is set, setting a key lets you read or
            update the active tab label via ``st.session_state[key]``. For
            more details, see `Widget behavior
            <https://docs.streamlit.io/develop/concepts/architecture/widget-behavior>`_.

            Additionally, if ``key`` is provided, it will be used as a
            CSS class name prefixed with ``st-key-``.

        on_change : "ignore", "rerun", callable, or None
            How the tabs should respond when the user switches tabs. This
            controls whether tabs track state and trigger reruns. ``on_change``
            can be one of the following values:

            - ``"ignore"`` (default): The tabs don't track state, unless
              ``bind="query-params"`` is set. Without state tracking, the
              ``.open`` attribute of each tab container returns ``None`` and
              all tab content runs regardless of which tab is selected.

            - ``"rerun"``: The tabs track state. Streamlit reruns the app when
              the user switches tabs. The ``.open`` attribute of each tab
              container returns its current state, which is ``True`` if it is
              selected and ``False`` if it isn't selected. This lets you skip
              expensive work in hidden tabs.

            - A callable: The tabs track state. Streamlit executes the callable
              as a callback function and reruns the app when the user switches
              tabs. The ``.open`` attribute of each tab container returns its
              state like when ``on_change="rerun"``. If you need to access
              label of the current tab inside your callback, fetch it through
              Session State.

            When the tabs track state, they can't be used inside
            Streamlit cache-decorated functions.

        args : list or tuple or None
            An optional list or tuple of args to pass to the ``on_change``
            callback.

        kwargs : dict or None
            An optional dict of kwargs to pass to the ``on_change`` callback.

        bind : "query-params" or None
            Binding mode for syncing the active tab with a URL query parameter.
            If this is ``None`` (default), the active tab is not synced to the
            URL. When this is set to ``"query-params"``, switching tabs updates
            the URL, and the active tab can be initialized or updated through a
            query parameter in the URL. This requires ``key`` to be set. The key
            is used as the query parameter name, and the value is the active
            tab's label. The value is the label string verbatim, so Markdown
            formatting in labels produces URLs with raw Markdown syntax and
            renaming a tab invalidates existing links.

            Invalid query parameter values are ignored and removed from the
            URL.

            When ``bind="query-params"`` is set, the tabs track state even if
            ``on_change`` is ``"ignore"`` (the default). Switching tabs still
            reruns the app, like ``on_change="rerun"``, so ``.open`` and Session
            State stay in sync. When the active tab equals the default tab, the
            query parameter is removed from the URL to keep it clean. A bound
            query parameter can't be set or deleted through ``st.query_params``;
            it can only be programmatically changed through ``st.session_state``.

            Tab labels must be non-empty and unique when ``bind="query-params"``
            is set, so each label maps unambiguously to a query-parameter value.

        Returns
        -------
        Sequence of TabContainers
            A sequence of ``TabContainer`` objects with ``.open`` properties to
            return the current state of the tabs if the tabs track state.

        Examples
        --------
        *Example 1: Use context management*

        You can use ``with`` notation to insert any element into a tab:

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            tab1, tab2, tab3 = st.tabs(["Cat", "Dog", "Owl"])

            with tab1:
                st.header("A cat")
                st.image("https://static.streamlit.io/examples/cat.jpg", width=200)
            with tab2:
                st.header("A dog")
                st.image("https://static.streamlit.io/examples/dog.jpg", width=200)
            with tab3:
                st.header("An owl")
                st.image("https://static.streamlit.io/examples/owl.jpg", width=200)

        .. output::
            https://doc-tabs1.streamlit.app/
            height: 620px

        *Example 2: Call methods directly*

        You can call methods directly on the returned objects:

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st
            from numpy.random import default_rng as rng

            df = rng(0).standard_normal((10, 1))

            tab1, tab2 = st.tabs(["📈 Chart", "🗃 Data"])

            tab1.subheader("A tab with a chart")
            tab1.line_chart(df)

            tab2.subheader("A tab with the data")
            tab2.write(df)

        .. output::
            https://doc-tabs2.streamlit.app/
            height: 700px

        *Example 3: Set the default tab and style the tab labels*

        Use the ``default`` parameter to set the default tab. You can also use
        Markdown in the tab labels.

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            tab1, tab2, tab3 = st.tabs(
                [":cat: Cat", ":dog: Dog", ":rainbow[Owl]"], default=":rainbow[Owl]"
            )

            with tab1:
                st.header("A cat")
                st.image("https://static.streamlit.io/examples/cat.jpg", width=200)
            with tab2:
                st.header("A dog")
                st.image("https://static.streamlit.io/examples/dog.jpg", width=200)
            with tab3:
                st.header("An owl")
                st.image("https://static.streamlit.io/examples/owl.jpg", width=200)

        .. output::
            https://doc-tabs3.streamlit.app/
            height: 620px

        **Example 4: Programmatically control the tab state**

        You can use a key to programmatically control the tab state or access
        the state in callbacks. Set ``on_change`` to ``"rerun"`` or a callable,
        or set ``bind="query-params"``, for the tabs to track state.

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st


            def switch_tab(tab):
                st.session_state.animal = tab


            def on_tab_change():
                st.toast(f"You opened the {st.session_state.animal} tab.")


            cat, dog, owl = st.tabs(
                ["Cat", "Dog", "Owl"], on_change=on_tab_change, key="animal"
            )

            if cat.open:
                with cat:
                    st.write("This is the cat")
            if dog.open:
                with dog:
                    st.write("This is the dog")
            if owl.open:
                with owl:
                    st.write("This is the owl")

            with st.container(horizontal=True):
                st.button("Cat", on_click=switch_tab, args=("Cat",))
                st.button("Dog", on_click=switch_tab, args=("Dog",))
                st.button("Owl", on_click=switch_tab, args=("Owl",))

        .. output::
            https://doc-tabs-callback.streamlit.app/
            height: 300px

        """
        if not tabs:
            raise StreamlitMissingRequiredParameterError(
                "tabs", detail="Provide at least one tab label."
            )

        if default and default not in tabs:
            raise StreamlitValueError(
                "default",
                ["a tab label from `tabs`"],
                detail=f"`{default}` is not in the list of tabs.",
            )

        for tab in tabs:
            if not isinstance(tab, str):
                raise StreamlitInvalidParameterTypeError(
                    "tabs",
                    type(tab).__name__,
                    ["a string for each tab label"],
                )

        on_change_callback = validate_on_change_mode(
            on_change,
            supported_modes=("rerun", "ignore"),
            none_supported=False,
        )

        # register_widget validates bind too, but an invalid value leaves the
        # tabs non-stateful, so that check is never reached. Validate up front.
        if bind is not None and bind != "query-params":
            raise StreamlitValueError("bind", ["'query-params'", "None"])

        if bind == "query-params":
            if any(not label for label in tabs):
                raise StreamlitValueError(
                    "tabs",
                    ["non-empty labels"],
                    detail="Tab labels must be non-empty when bind='query-params'.",
                )
            if len(set(tabs)) != len(tabs):
                raise StreamlitValueError(
                    "tabs",
                    ["unique labels"],
                    detail="Tab labels must be unique when bind='query-params'.",
                )

        key = to_key(key)
        default_index = tabs.index(default) if default else 0
        default_label = tabs[default_index]
        is_stateful = on_change != "ignore" or bind == "query-params"

        element_id: str | None = None
        block_id: str | None = None
        current_tab_label = default_label

        if is_stateful:
            is_callback = on_change_callback is not None
            check_widget_policies(
                self.dg,
                key,
                on_change=on_change_callback,
                default_value=None,
                writes_allowed=True,
                enable_check_callback_rules=is_callback,
            )

            ctx = get_script_run_ctx()

            element_id = compute_and_register_element_id(
                "tabs",
                user_key=key,
                key_as_main_identity=False,
                dg=self.dg,
                tabs=tuple(tabs),
                width=width,
                height=height,
                default=default,
            )
            block_id = element_id

            serde = _TabsSerde(default_label=default_label, labels=list(tabs))

            tabs_state = register_widget(
                element_id,
                deserializer=serde.deserialize,
                serializer=serde.serialize,
                validator=serde.validate,
                ctx=ctx,
                value_type="string_value",
                on_change_handler=on_change_callback,
                args=args if is_callback else None,
                kwargs=kwargs if is_callback else None,
                bind=bind,
                clearable=False,
                formatted_options=list(tabs),
            )

            current_tab_label = tabs_state.value
            if current_tab_label not in tabs:
                current_tab_label = default_label
                if key is not None:
                    # Keep session state and .open aligned (matches st.selectbox)
                    # when the stored label is no longer valid. For bound tabs,
                    # also drop a stale URL param that may still reference it.
                    get_session_state().reset_state_value(str(key), default_label)
                    if bind == "query-params":
                        with get_session_state().query_params() as qp:
                            qp.remove_param(str(key))
        elif key is not None:
            block_id = compute_and_register_element_id(
                "tabs",
                user_key=key,
                key_as_main_identity=False,
                dg=self.dg,
            )

        def tab_proto(label: str) -> BlockProto:
            tab_proto = BlockProto()
            tab_proto.tab.label = label
            tab_proto.allow_empty = True
            return tab_proto

        block_proto = BlockProto()
        block_proto.tab_container.SetInParent()
        validate_width(width)
        block_proto.width_config.CopyFrom(get_width_config(width))

        validate_height(height, allow_content=True)
        block_proto.height_config.CopyFrom(get_height_config(height))
        if isinstance(height, int):
            # Ensure the fixed-height tab container renders even when the
            # active tab is empty, so the reserved space is preserved.
            block_proto.allow_empty = True

        # Compute the current tab index from the label
        try:
            current_tab_index = tabs.index(current_tab_label)
        except ValueError:
            current_tab_index = default_index

        block_proto.tab_container.default_tab_index = current_tab_index

        if is_stateful and element_id is not None:
            block_proto.tab_container.id = element_id

        # Send the original default label because default_tab_index tracks the
        # current selection.
        if bind == "query-params" and key is not None:
            block_proto.tab_container.query_param_key = str(key)
            block_proto.tab_container.default_tab_label = default_label

        if block_id is not None:
            block_proto.id = block_id

        tab_cls = get_dg_singleton_instance().tab_container_cls
        tab_container = self.dg._block(
            block_proto,
            # Only a stateful tab container is addressable: the tab a client
            # asks for is a widget value the script reads on the next run.
            # Otherwise the open tab is browser-local state the server never
            # learns, so there is nothing to report or set.
            agent_props=agent_spec.block(
                "tabs",
                key=element_id or key,
                action="value" if is_stateful else None,
                value_schema=agent_spec.STRING if is_stateful else None,
                # A request selects a tab by its label. That list is `tabs`,
                # not an `options` parameter. A stateless container has no
                # action, so it publishes no membership list.
                choices=list(tabs) if is_stateful else None,
                tabs=list(tabs),
                on_change=_reported_on_change(on_change, stateful=is_stateful),
            ),
        )

        tab_dgs: list[TabContainer] = []
        for index, tab_label in enumerate(tabs):
            tab_dg = cast(
                "TabContainer",
                tab_container._block(
                    tab_proto(tab_label),
                    dg_type=tab_cls,
                    agent_props=agent_spec.block(
                        "tab",
                        label=tab_label,
                        # The tab a browser shows first. Stateful tabs report the
                        # open one as the container's `value` instead.
                        open=None if is_stateful else index == current_tab_index,
                    ),
                ),
            )
            if is_stateful:
                tab_dg.open = tab_label == current_tab_label
            tab_dgs.append(tab_dg)

        return tuple(tab_dgs)

    @gather_metrics("expander")
    def expander(
        self,
        label: str,
        expanded: bool = False,
        *,
        key: Key | None = None,
        icon: str | None = None,
        type: ExpandableType = "default",
        width: WidthWithoutContent = "stretch",
        on_change: Literal["ignore", "rerun"] | WidgetCallback = "ignore",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
        bind: BindOption = None,
    ) -> ExpanderContainer:
        r"""Insert a multi-element container that can be expanded/collapsed.

        Inserts a container into your app that can be used to hold multiple elements
        and can be expanded or collapsed by the user. When collapsed, all that is
        visible is the provided label.

        To add elements to the returned container, you can use the ``with`` notation
        (preferred) or just call methods directly on the returned object. See
        examples below.

        By default, all content within the expander is computed and sent to the
        frontend, even if the expander is closed. To enable lazy execution
        where content only runs when the expander is open, use
        ``on_change="rerun"``, pass a callable to ``on_change``, or set
        ``bind="query-params"`` (with ``key``). The ``.open`` property
        indicates whether the expander is currently open when state tracking is
        enabled, letting you conditionally render expensive content.

        .. note::

            To follow best design practices and maintain a good appearance on
            all screen sizes, don't nest expanders.

        Parameters
        ----------
        label : str
            A string to use as the header for the expander. The label can optionally
            contain GitHub-flavored Markdown of the following types: Bold, Italics,
            Strikethroughs, Inline Code, Links, and Images. Images display like
            icons, with a max height equal to the font height.

            Unsupported Markdown elements are unwrapped so only their children
            (text contents) render. Common block-level Markdown (headings,
            lists, blockquotes) is automatically escaped and displays as
            literal text in labels.

            See the ``body`` parameter of |st.markdown|_ for additional,
            supported Markdown directives.

            .. |st.markdown| replace:: ``st.markdown``
            .. _st.markdown: https://docs.streamlit.io/develop/api-reference/text/st.markdown

        expanded : bool
            If True, initializes the expander in "expanded" state. Defaults to
            False (collapsed).

        key : str, int, or None
            An optional string or integer to use as the unique key for
            the widget. If this is ``None`` (default), a key will be
            generated for the widget based on the values of the other
            parameters. No two widgets may have the same key.

            When ``on_change`` is set to ``"rerun"`` or a callable, or when
            ``bind="query-params"`` is set, setting a key lets you read or update
            the expanded state via ``st.session_state[key]``. For more details,
            see `Widget behavior
            <https://docs.streamlit.io/develop/concepts/architecture/widget-behavior>`_.

            Additionally, if ``key`` is provided, it will be used as a
            CSS class name prefixed with ``st-key-``.

        icon : str, None
            An optional emoji or icon to display next to the expander label. If ``icon``
            is ``None`` (default), no icon is displayed, except with
            ``type="step"``, which falls back to a faded circle placeholder. If
            ``icon`` is a string, the following options are valid:

            - A single-character emoji. For example, you can set ``icon="🚨"``
              or ``icon="🔥"``. Emoji short codes are not supported.

            - An icon from the Material Symbols library (rounded style) in the
              format ``":material/icon_name:"`` where "icon_name" is the name
              of the icon in snake case.

              For example, ``icon=":material/thumb_up:"`` will display the
              Thumb Up icon. Find additional icons in the `Material Symbols \
              <https://fonts.google.com/icons?icon.set=Material+Symbols&icon.style=Rounded>`_
              font library.

            - ``"spinner"``: Displays a spinner as an icon.

        type : "default", "compact", or "step"
            The visual style of the expander. This can be one of the following:

            - ``"default"`` (default): The expander is displayed with a border
              and background.
            - ``"compact"``: The expander is rendered as a minimal inline
              toggle, ideal for displaying AI reasoning, thoughts, or
              collapsible metadata without visual clutter.
            - ``"step"``: The expander is rendered as a timeline step with an
              icon column and a vertical connector line. Consecutive step
              containers form a connected timeline, which is useful for
              chain-of-thought output, multi-stage pipelines, and activity
              feeds. A step without content ends the timeline. Any other
              element between two steps starts a new timeline segment, even an
              invisible one like ``st.empty()``.

        width : "stretch" or int
            The width of the expander container. This can be one of the following:

            - ``"stretch"`` (default): The width of the container matches the
              width of the parent container.
            - An integer specifying the width in pixels: The container has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the container matches the width
              of the parent container.

        on_change : "ignore", "rerun", or callable
            How the expander should respond when the user expands or
            collapses it. This controls whether the expander tracks state
            and triggers reruns. ``on_change`` can be one of the following:

            - ``"ignore"`` (default): Unless ``bind="query-params"`` is set,
              the expander doesn't track state. All expander content runs
              regardless of whether the expander is open or closed. The
              ``.open`` attribute of the expander container returns ``None``
              when state tracking is disabled.

            - ``"rerun"``: The expander tracks state. Streamlit reruns the app
              when the user expands or collapses the expander. The ``.open``
              attribute of the expander container returns the current state,
              which is ``True`` if the expander is open and ``False`` if it's
              closed. This lets you skip expensive work when the expander is
              closed.

            - A callable: The expander tracks state. Streamlit executes the
              callable as a callback function and reruns the app when the user
              expands or collapses the expander. The ``.open`` attribute of the
              expander container returns its state like when
              ``on_change="rerun"``. If you need to access the current state
              inside your callback, fetch it through Session State.

            When the expander tracks state, it can't be used inside Streamlit
            cache-decorated functions.

        args : list or tuple or None
            An optional list or tuple of args to pass to the ``on_change``
            callback.

        kwargs : dict or None
            An optional dict of kwargs to pass to the ``on_change``
            callback.

        bind : "query-params" or None
            Binding mode for syncing the expander's expanded state with a URL
            query parameter. If this is ``None`` (default), the expanded state
            is not synced to the URL. When this is set to ``"query-params"``,
            changes to the expander update the URL, and the expander can be
            initialized or updated through a query parameter in the URL. This
            requires ``key`` to be set. The key is used as the query parameter
            name.

            When ``bind="query-params"`` is set, the expander tracks state even
            if ``on_change`` is ``"ignore"`` (the default). Toggling still
            reruns the app, like ``on_change="rerun"``, so ``.open`` and Session
            State stay in sync. When the expander's state equals its default,
            the query parameter is removed from the URL to keep it clean. A
            bound query parameter can't be set or deleted through
            ``st.query_params``; it can only be programmatically changed through
            ``st.session_state``.

        Returns
        -------
        ExpanderContainer
            An ``ExpanderContainer`` object with an ``.open`` property to return
            the current state of the expander if the expander tracks state.

        Examples
        --------
        **Example 1: Use context management**
        You can use the ``with`` notation to insert any element into an expander

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            st.bar_chart({"data": [1, 5, 2, 6, 2, 1]})

            with st.expander("See explanation"):
                st.write('''
                    The chart above shows some numbers I picked for you.
                    I rolled actual dice for these, so they're *guaranteed* to
                    be random.
                ''')
                st.image("https://static.streamlit.io/examples/dice.jpg")

        .. output::
            https://doc-expander.streamlit.app/
            height: 750px

        **Example 2: Call methods directly**

        You can call methods directly on the returned object:

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            st.bar_chart({"data": [1, 5, 2, 6, 2, 1]})

            expander = st.expander("See explanation")
            expander.write('''
                The chart above shows some numbers I picked for you.
                I rolled actual dice for these, so they're *guaranteed* to
                be random.
            ''')
            expander.image("https://static.streamlit.io/examples/dice.jpg")

        .. output::
            https://doc-expander.streamlit.app/
            height: 750px

        **Example 3: Programmatically control the expander state**

        You can use a key to programmatically control the expander state or
        access the state in callbacks. Set ``on_change`` to ``"rerun"`` or a
        callable, or set ``bind="query-params"``, for the expander to track
        state.

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st


            def toggle_expander():
                st.session_state.summary = not st.session_state.summary

            def on_expander_change():
                if st.session_state.summary:
                    st.toast("You opened the expander.")
                else:
                    st.toast("You closed the expander.")


            with st.expander("Open expander", on_change=on_expander_change, key="summary"):
                st.write("This is the expander")

            st.button("Toggle expander", on_click=toggle_expander)

        .. output::
            https://doc-expander-callback.streamlit.app/
            height: 300px

        **Example 4: Display a timeline of steps**

        Use ``type="step"`` to turn consecutive expanders into a connected
        timeline. The last step is empty, so it terminates the timeline.

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            with st.expander("Understanding the question", type="step"):
                st.write("Parsed: 'What is the weather in NYC?'")

            with st.expander("Searching for information", type="step"):
                st.json({"sources": ["weather.gov", "accuweather.com"]})

            # A step with no content terminates the timeline.
            st.expander("Generating response", type="step")

        .. output::
            https://doc-expander-step.streamlit.app/
            height: 300px

        """
        if label is None:
            raise StreamlitMissingRequiredParameterError("label")

        on_change_callback = validate_on_change_mode(
            on_change,
            supported_modes=("rerun", "ignore"),
            none_supported=False,
        )

        if type not in EXPANDABLE_TYPE_TO_PROTO_MAPPING:
            raise StreamlitValueError(
                "type", [repr(name) for name in EXPANDABLE_TYPE_TO_PROTO_MAPPING]
            )

        # register_widget validates bind too, but an invalid value leaves the
        # expander non-stateful, so that check is never reached. Validate up front.
        if bind is not None and bind != "query-params":
            raise StreamlitValueError("bind", ["'query-params'", "None"])

        key = to_key(key)
        is_stateful = on_change != "ignore" or bind == "query-params"

        current_expanded = expanded
        element_id: str | None = None
        block_id: str | None = None

        if is_stateful:
            is_callback = on_change_callback is not None
            check_widget_policies(
                self.dg,
                key,
                on_change=on_change_callback,
                default_value=None,
                writes_allowed=True,
                enable_check_callback_rules=is_callback,
            )

            ctx = get_script_run_ctx()

            element_id = compute_and_register_element_id(
                "expander",
                user_key=key,
                key_as_main_identity=False,
                dg=self.dg,
                label=label,
                expanded=expanded,
                icon=icon,
                width=width,
                type=type,
            )
            block_id = element_id

            serde = _ExpanderSerde(expanded=expanded)

            expander_state = register_widget(
                element_id,
                deserializer=serde.deserialize,
                serializer=serde.serialize,
                ctx=ctx,
                value_type="bool_value",
                on_change_handler=on_change_callback,
                args=args if is_callback else None,
                kwargs=kwargs if is_callback else None,
                bind=bind,
                clearable=False,
            )

            current_expanded = expander_state.value
        elif key is not None:
            block_id = compute_and_register_element_id(
                "expander",
                user_key=key,
                key_as_main_identity=False,
                dg=self.dg,
                type=type,
            )
        expandable_proto = BlockProto.Expandable()
        expandable_proto.expanded = current_expanded
        expandable_proto.label = label
        expandable_proto.type = EXPANDABLE_TYPE_TO_PROTO_MAPPING[type]
        if icon is not None:
            expandable_proto.icon = validate_icon_or_emoji(icon)

        if is_stateful and element_id is not None:
            expandable_proto.id = element_id

        # register_widget already requires a key when bind="query-params"; keep
        # the guard for symmetry with checkbox.py.
        if bind == "query-params" and key is not None:
            expandable_proto.query_param_key = str(key)
            expandable_proto.default_expanded = expanded

        block_proto = BlockProto()
        block_proto.allow_empty = True
        block_proto.expandable.CopyFrom(expandable_proto)
        validate_width(width)
        block_proto.width_config.CopyFrom(get_width_config(width))

        if block_id is not None:
            block_proto.id = block_id

        expander_dg = cast(
            "ExpanderContainer",
            self.dg._block(
                block_proto=block_proto,
                dg_type=get_dg_singleton_instance().expander_container_cls,
                # st.expander and st.status share the Expandable proto, so the
                # command name has to be passed explicitly. Only a stateful
                # expander is addressable: otherwise whether it is open is
                # browser-local state the server never learns, and an app that
                # renders its contents lazily has nothing a client can open.
                agent_props=agent_spec.block(
                    "expander",
                    key=element_id or key,
                    action="value" if is_stateful else None,
                    value_schema=agent_spec.BOOLEAN if is_stateful else None,
                    label=label,
                    # For a stateful expander only the starting state, which
                    # `value` reports from then on.
                    expanded=None if is_stateful else expanded,
                    icon=icon,
                    # "compact" and "step" say what the contents are, such as
                    # reasoning or the stages of a timeline.
                    type=type,
                    on_change=_reported_on_change(on_change, stateful=is_stateful),
                ),
            ),
        )

        if is_stateful:
            expander_dg.open = current_expanded

        return expander_dg

    @gather_metrics("popover")
    def popover(
        self,
        label: str,
        *,
        type: Literal["primary", "secondary", "tertiary"] = "secondary",
        help: str | None = None,
        icon: str | None = None,
        disabled: bool = False,
        use_container_width: bool | None = None,
        width: Width = "content",
        wrap: bool | None = None,
        size: ButtonLikeSize | None = None,
        key: Key | None = None,
        on_change: Literal["ignore", "rerun"] | WidgetCallback = "ignore",
        args: WidgetArgs | None = None,
        kwargs: WidgetKwargs | None = None,
    ) -> PopoverContainer:
        r"""Insert a popover container.

        Inserts a multi-element container as a popover. It consists of a button-like
        element and a container that opens when the button is clicked.

        To add elements to the returned container, you can use the "with"
        notation (preferred) or just call methods directly on the returned object.
        See examples below.

        Interacting with widgets inside of an open popover will rerun the app
        while keeping the popover open. Clicking outside of the popover will
        close it.

        By default, all content within the popover is computed and sent to the
        frontend, and the app doesn't rerun when the popover is opened or
        closed. To enable lazy execution where content only runs when the
        popover is open, use ``on_change="rerun"`` or pass a callable to
        ``on_change``. The ``.open`` property indicates whether the popover is
        currently open, letting you conditionally render expensive content.

        .. note::
            To follow best design practices, don't nest popovers.

        Parameters
        ----------
        label : str
            The label of the button that opens the popover container.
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

            .. |st.markdown| replace:: ``st.markdown``
            .. _st.markdown: https://docs.streamlit.io/develop/api-reference/text/st.markdown

        help : str or None
            A tooltip that gets displayed when the popover button is hovered
            over. If this is ``None`` (default), no tooltip is displayed.

            The tooltip can optionally contain GitHub-flavored Markdown,
            including the Markdown directives described in the ``body``
            parameter of ``st.markdown``.

        type : "primary", "secondary", or "tertiary"
            An optional string that specifies the button type. This can be one
            of the following:

            - ``"primary"``: The button's background is the app's primary color
              for additional emphasis.
            - ``"secondary"`` (default): The button's background coordinates
              with the app's background color for normal emphasis.
            - ``"tertiary"``: The button is plain text without a border or
              background for subtlety.

        icon : str
            An optional emoji or icon to display next to the button label. If ``icon``
            is ``None`` (default), no icon is displayed. If ``icon`` is a
            string, the following options are valid:

            - A single-character emoji. For example, you can set ``icon="🚨"``
              or ``icon="🔥"``. Emoji short codes are not supported.

            - An icon from the Material Symbols library (rounded style) in the
              format ``":material/icon_name:"`` where "icon_name" is the name
              of the icon in snake case.

              For example, ``icon=":material/thumb_up:"`` will display the
              Thumb Up icon. Find additional icons in the `Material Symbols \
              <https://fonts.google.com/icons?icon.set=Material+Symbols&icon.style=Rounded>`_
              font library.

            - ``"spinner"``: Displays a spinner as an icon.

        disabled : bool
            An optional boolean that disables the popover button if set to
            ``True``. The default is ``False``.

        use_container_width : bool
            Whether to expand the button's width to fill its parent container.
            If ``use_container_width`` is ``False`` (default), Streamlit sizes
            the button to fit its content. If ``use_container_width`` is
            ``True``, the width of the button matches its parent container.

            In both cases, if the content of the button is wider than the
            parent container, the content will line wrap.

            The popover container's minimum width matches the width of its
            button. The popover container may be wider than its button to fit
            the container's content.

            .. deprecated::
                ``use_container_width`` is deprecated and will be removed in a
                future release. For ``use_container_width=True``, use
                ``width="stretch"``. For ``use_container_width=False``, use
                ``width="content"``.

        width : int, "stretch", or "content"
            The width of the button. This can be one of the following:

            - ``"content"`` (default): The width of the button matches the
              width of its content, but doesn't exceed the width of the parent
              container.
            - ``"stretch"``: The width of the button matches the width of the
              parent container.
            - An integer specifying the width in pixels: The button has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the button matches the width
              of the parent container.

            The popover container's minimum width matches the width of its
            button. The popover container may be wider than its button to fit
            the container's contents.

        wrap : bool or None
            Whether the popover button's label can wrap onto multiple lines.
            This can be one of the following:

            - ``None`` (default): Streamlit decides based on the surrounding
              layout. Inside a horizontal container or when directly placed
              in a column (not nested in another container), the button keeps its standard, single-row height
              and truncates an overflowing label with an ellipsis; in other
              layouts, the label wraps onto additional lines.
            - ``True``: If the label is too wide for the button, it wraps onto
              additional lines and the button grows taller.
            - ``False``: The button keeps its standard, single-row height. A
              label that is too wide is truncated with an ellipsis.

            When a single-row label is truncated with an ellipsis and no
            ``help`` is set, hovering reveals the full label. The icon and
            chevron remain visible.

        size : "small", "medium", "large", or None
            The minimum height of the popover button. This can be one of
            the following:

            - ``None`` (default): The popover button uses the standard
              height, which looks the same as ``"large"``, or ``"small"``
              inside a card's ``header_extras``.
            - ``"small"``: 1.5rem, matching checkboxes and toggles.
            - ``"medium"``: 2rem, matching pills and segmented controls.
            - ``"large"``: 2.5rem, matching text inputs and select boxes.

            Each size also sets its own padding. The label font size doesn't
            change, and a label that wraps onto several lines makes the
            popover button taller. ``size`` doesn't change what ``width``
            means, but with ``width="content"`` ``"small"`` makes the
            popover button narrower. Use ``"small"`` for dense desktop
            toolbars, because touch screens need larger targets.

        key : str, int, or None
            An optional string or integer to use as the unique key for
            the widget. If this is ``None`` (default), a key will be
            generated for the widget based on the values of the other
            parameters. No two widgets may have the same key.

            When ``on_change`` is set to ``"rerun"`` or a callable, setting a
            key lets you read or update the open/closed state via
            ``st.session_state[key]``. For more details, see `Widget behavior
            <https://docs.streamlit.io/develop/concepts/architecture/widget-behavior>`_.

            Additionally, if ``key`` is provided, it will be used as a
            CSS class name prefixed with ``st-key-``.

        on_change : "ignore", "rerun", or callable
            How the popover should respond when the user opens or closes it.
            This controls whether the popover tracks state and triggers
            reruns. ``on_change`` can be one of the following values:

            - ``"ignore"`` (default): The popover doesn't track state. All
              popover content runs regardless of whether the popover is open or
              closed. The ``.open`` attribute of the popover container returns
              ``None``.

            - ``"rerun"``: The popover tracks state. Streamlit reruns the app
              when the user opens or closes the popover. The ``.open``
              attribute of the popover container returns the current state,
              which is ``True`` if the popover is open and ``False`` if it's
              closed. This lets you skip expensive work when the popover is
              closed.

            - A callable: The popover tracks state. Streamlit executes the
              callable as a callback function and reruns the app when the user
              opens or closes the popover. The ``.open`` attribute of the
              popover container returns its state like when
              ``on_change="rerun"``. If you need to access the current state
              inside your callback, fetch it through Session State.

            When the popover tracks state, it can't be used inside Streamlit
            cache-decorated functions.

        args : list or tuple or None
            An optional list or tuple of args to pass to the ``on_change``
            callback.

        kwargs : dict or None
            An optional dict of kwargs to pass to the ``on_change`` callback.

        Returns
        -------
        PopoverContainer
            A ``PopoverContainer`` object with an ``.open`` property to return
            the current state of the popover if the popover tracks state.

        Examples
        --------
        **Example 1: Use context management**
        You can use the ``with`` notation to insert any element into a popover:

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            with st.popover("Open popover"):
                st.markdown("Hello World 👋")
                name = st.text_input("What's your name?")

            st.write("Your name:", name)

        .. output::
            https://doc-popover.streamlit.app/
            height: 400px

        **Example 2: Call methods directly**

        You can call methods directly on the returned object:

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            popover = st.popover("Filter items")
            red = popover.checkbox("Show red items.", True)
            blue = popover.checkbox("Show blue items.", True)

            if red:
                st.write(":red[This is a red item.]")
            if blue:
                st.write(":blue[This is a blue item.]")

        .. output::
            https://doc-popover2.streamlit.app/
            height: 400px

        **Example 3: Programmatically control the popover state**

        You can use a key to programmatically control the popover state or
        access the state in callbacks. You must set the ``on_change`` parameter
        for the popover to track state.

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st


            def toggle_popover():
                st.session_state.drawer = not st.session_state.drawer

            def on_popover_change():
                if st.session_state.drawer:
                    st.toast("You opened the popover.")
                else:
                    st.toast("You closed the popover.")


            with st.popover("Open popover", on_change=on_popover_change, key="drawer"):
                st.write("This is the popover")
                st.button("Close popover", on_click=toggle_popover)

            st.button("Open popover", on_click=toggle_popover)

        .. output::
            https://doc-popover-callback.streamlit.app/
            height: 300px

        """
        if label is None:
            raise StreamlitMissingRequiredParameterError("label")

        if use_container_width is not None:
            show_deprecation_warning(
                make_use_container_width_warning(use_container_width),
                show_in_browser=False,
            )
            width = "stretch" if use_container_width else "content"

        # Checks whether the entered button type is one of the allowed options
        if type not in {"primary", "secondary", "tertiary"}:
            raise StreamlitValueError(
                "type", ["'primary'", "'secondary'", "'tertiary'"]
            )

        size_proto = get_button_like_size_proto(size)

        on_change_callback = validate_on_change_mode(
            on_change,
            supported_modes=("rerun", "ignore"),
            none_supported=False,
        )

        key = to_key(key)
        is_stateful = on_change != "ignore"

        current_open = False
        element_id: str | None = None
        block_id: str | None = None

        if is_stateful:
            is_callback = on_change_callback is not None
            check_widget_policies(
                self.dg,
                key,
                on_change=on_change_callback,
                default_value=None,
                writes_allowed=True,
                enable_check_callback_rules=is_callback,
            )

            ctx = get_script_run_ctx()

            # `size` stays out of the ID so the open state survives a size change.
            element_id = compute_and_register_element_id(
                "popover",
                user_key=key,
                key_as_main_identity=False,
                dg=self.dg,
                label=label,
                type=type,
                help=help,
                icon=icon,
                disabled=disabled,
                width=width,
            )
            block_id = element_id

            serde = _PopoverSerde()

            popover_state = register_widget(
                element_id,
                deserializer=serde.deserialize,
                serializer=serde.serialize,
                ctx=ctx,
                value_type="bool_value",
                on_change_handler=on_change_callback,
                args=args if is_callback else None,
                kwargs=kwargs if is_callback else None,
                disabled=disabled,
            )

            current_open = popover_state.value
        elif key is not None:
            block_id = compute_and_register_element_id(
                "popover",
                user_key=key,
                key_as_main_identity=False,
                dg=self.dg,
            )

        popover_proto = BlockProto.Popover()
        popover_proto.label = label
        popover_proto.disabled = disabled
        popover_proto.type = type
        popover_proto.open = current_open
        popover_proto.size = size_proto
        if wrap is not None:
            popover_proto.wrap = wrap
        if help:
            popover_proto.help = str(help)
        if icon is not None:
            popover_proto.icon = validate_icon_or_emoji(icon)

        if is_stateful and element_id is not None:
            popover_proto.id = element_id

        block_proto = BlockProto()
        block_proto.allow_empty = True
        block_proto.popover.CopyFrom(popover_proto)

        validate_width(width, allow_content=True)
        block_proto.width_config.CopyFrom(get_width_config(width))

        if block_id is not None:
            block_proto.id = block_id

        popover_dg = cast(
            "PopoverContainer",
            self.dg._block(
                block_proto=block_proto,
                dg_type=get_dg_singleton_instance().popover_container_cls,
                # Addressable only when stateful, for the same reason as
                # st.expander: otherwise being open is browser-local state.
                agent_props=agent_spec.block(
                    "popover",
                    key=element_id or key,
                    action="value" if is_stateful else None,
                    value_schema=agent_spec.BOOLEAN if is_stateful else None,
                    label=label,
                    type=type,
                    help=popover_proto.help or None,
                    icon=icon,
                    disabled=disabled,
                    # A stateful popover reports whether it is open as `value`.
                    open=None if is_stateful else current_open,
                    on_change=_reported_on_change(on_change, stateful=is_stateful),
                ),
            ),
        )

        if is_stateful:
            popover_dg.open = current_open

        return popover_dg

    @gather_metrics("status")
    def status(
        self,
        label: str,
        *,
        expanded: bool = False,
        state: Literal["running", "complete", "error"] = "running",
        type: ExpandableType = "default",
        width: WidthWithoutContent = "stretch",
    ) -> StatusContainer:
        r"""Insert a status container to display output from long-running tasks.

        Inserts a container into your app that is typically used to show the status and
        details of a process or task. The container can hold multiple elements and can
        be expanded or collapsed by the user similar to ``st.expander``.
        When collapsed, all that is visible is the status icon and label.

        The label, state, and expanded state can all be updated by calling ``.update()``
        on the returned object. To add elements to the returned container, you can
        use ``with`` notation (preferred) or just call methods directly on the returned
        object.

        By default, ``st.status()`` initializes in the "running" state. When called using
        ``with`` notation, it automatically updates to the "complete" state at the end
        of the "with" block. See examples below for more details.

        .. note::
            All content within the status container is computed and sent to the
            frontend, even if the status container is closed.

            To follow best design practices and maintain a good appearance on
            all screen sizes, don't nest status containers.

        Parameters
        ----------
        label : str
            The initial label of the status container. The label can optionally
            contain GitHub-flavored Markdown of the following types: Bold, Italics,
            Strikethroughs, Inline Code, Links, and Images. Images display like
            icons, with a max height equal to the font height.

            Unsupported Markdown elements are unwrapped so only their children
            (text contents) render. Common block-level Markdown (headings,
            lists, blockquotes) is automatically escaped and displays as
            literal text in labels.

            See the ``body`` parameter of |st.markdown|_ for additional,
            supported Markdown directives.

            .. |st.markdown| replace:: ``st.markdown``
            .. _st.markdown: https://docs.streamlit.io/develop/api-reference/text/st.markdown

        expanded : bool
            If True, initializes the status container in "expanded" state. Defaults to
            False (collapsed).

        state : "running", "complete", or "error"
            The initial state of the status container which determines which icon is
            shown:

            - ``running`` (default): A spinner icon is shown.
            - ``complete``: A checkmark icon is shown.
            - ``error``: An error icon is shown.

        type : "default", "compact", or "step"
            The visual style of the status container. This can be one of the
            following:

            - ``"default"`` (default): The container is displayed with a border
              and background.
            - ``"compact"``: The container is rendered as a minimal inline
              toggle, ideal for displaying AI reasoning or task progress
              without visual clutter.
            - ``"step"``: The container is rendered as a timeline step with an
              icon column and a vertical connector line. Consecutive step
              containers form a connected timeline, which is useful for
              chain-of-thought output, multi-stage pipelines, and activity
              feeds. A step without content ends the timeline. Any other
              element between two steps starts a new timeline segment, even an
              invisible one like ``st.empty()``.

        width : "stretch" or int
            The width of the status container. This can be one of the following:

            - ``"stretch"`` (default): The width of the container matches the
              width of the parent container.
            - An integer specifying the width in pixels: The container has a
              fixed width. If the specified width is greater than the width of
              the parent container, the width of the container matches the width
              of the parent container.

        Returns
        -------
        StatusContainer
            A mutable status container that can hold multiple elements. The label, state,
            and expanded state can be updated after creation via ``.update()``.

        Examples
        --------
        You can use the ``with`` notation to insert any element into an status container:

        >>> import time
        >>> import streamlit as st
        >>>
        >>> with st.status("Downloading data..."):
        ...     st.write("Searching for data...")
        ...     time.sleep(2)
        ...     st.write("Found URL.")
        ...     time.sleep(1)
        ...     st.write("Downloading data...")
        ...     time.sleep(1)
        >>>
        >>> st.button("Rerun")

        .. output::
            https://doc-status.streamlit.app/
            height: 300px

        You can also use ``.update()`` on the container to change the label, state,
        or expanded state:

        >>> import time
        >>> import streamlit as st
        >>>
        >>> with st.status("Downloading data...", expanded=True) as status:
        ...     st.write("Searching for data...")
        ...     time.sleep(2)
        ...     st.write("Found URL.")
        ...     time.sleep(1)
        ...     st.write("Downloading data...")
        ...     time.sleep(1)
        ...     status.update(
        ...         label="Download complete!", state="complete", expanded=False
        ...     )
        >>>
        >>> st.button("Rerun")

        .. output::
            https://doc-status-update.streamlit.app/
            height: 300px

        With ``type="step"``, consecutive status containers form a connected
        timeline. The last step is empty, so it terminates the timeline:

        .. code-block:: python
            :filename: streamlit_app.py

            import time

            import streamlit as st

            with st.status("Loading data", type="step"):
                time.sleep(1)
                st.write("Loaded 1,234 records.")

            with st.status("Analyzing data", type="step"):
                time.sleep(1)
                st.write("Found 3 anomalies.")

            # A step with no content terminates the timeline.
            st.status("Report ready", state="complete", type="step")

        .. output::
            https://doc-status-step.streamlit.app/
            height: 300px

        """
        return get_dg_singleton_instance().status_container_cls._create(
            self.dg, label, expanded=expanded, state=state, type=type, width=width
        )

    def _dialog(
        self,
        title: str,
        *,
        width: DialogWidth = "small",
        position: Literal["left", "center", "right"] = "center",
        dismissible: bool = True,
        icon: str | None = None,
        on_dismiss: Literal["ignore", "rerun"] | WidgetCallback = "ignore",
    ) -> Dialog:
        """Inserts the dialog container.

        Marked as internal because it is used by the dialog_decorator and is not supposed to be used directly.
        The dialog_decorator also has a more descriptive docstring since it is user-facing.
        """
        return get_dg_singleton_instance().dialog_container_cls._create(
            self.dg,
            title,
            width=width,
            position=position,
            dismissible=dismissible,
            icon=icon,
            on_dismiss=on_dismiss,
        )

    @property
    def dg(self) -> DeltaGenerator:
        """The associated DeltaGenerator."""
        return cast("DeltaGenerator", self)
