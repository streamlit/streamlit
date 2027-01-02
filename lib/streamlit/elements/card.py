# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

from typing import TYPE_CHECKING, Final, cast

from streamlit import logger
from streamlit.delta_generator_singletons import get_dg_singleton_instance
from streamlit.elements.lib import agent_spec
from streamlit.elements.lib.layout_utils import (
    Height,
    Width,
    get_align,
    get_gap_config,
    get_height_config,
    get_justify,
    get_width_config,
    validate_bool_arg,
    validate_height,
    validate_width,
)
from streamlit.elements.lib.theme_utils import ThemeConfig, serialize_theme_override
from streamlit.elements.lib.utils import Key, compute_and_register_element_id, to_key
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitMissingRequiredParameterError,
)
from streamlit.proto.Block_pb2 import Block as BlockProto
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.string_util import to_help_str, to_str, validate_icon_or_emoji

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.elements.lib.card_container import CardContainer

_LOGGER: Final = logger.get_logger(__name__)


def _header_extras_proto() -> BlockProto:
    """Build the horizontal header slot for controls beside the title.

    Every card child is a plain flex container, so the frontend lays out slot
    and body content like any other container. A child with no content isn't
    rendered.

    The slot itself does not wrap: controls stay on one row and scroll when
    they overflow. Justify is start, not end: end-justified overflow spills
    off the start edge where it cannot be scrolled into view. The outer
    header wrapper right-aligns the slot with margin-left: auto, and wraps
    the whole slot under the title when the title and slot no longer fit
    side by side.
    """
    block_proto = BlockProto()
    block_proto.allow_empty = False
    flex = block_proto.flex_container
    flex.border = False
    flex.gap_config.CopyFrom(get_gap_config("xsmall"))
    flex.direction = BlockProto.FlexContainer.Direction.HORIZONTAL
    flex.wrap = False
    flex.justify = get_justify("left")
    flex.align = get_align("center")
    block_proto.width_config.CopyFrom(get_width_config("content"))
    block_proto.height_config.CopyFrom(get_height_config("content"))
    return block_proto


def _body_proto() -> BlockProto:
    """Build the vertical body block, which fills the card below its header."""
    block_proto = BlockProto()
    block_proto.allow_empty = False
    flex = block_proto.flex_container
    flex.border = False
    flex.gap_config.CopyFrom(get_gap_config("small"))
    flex.direction = BlockProto.FlexContainer.Direction.VERTICAL
    flex.wrap = False
    flex.justify = get_justify("top")
    flex.align = get_align("left")
    block_proto.width_config.CopyFrom(get_width_config("stretch"))
    block_proto.height_config.CopyFrom(get_height_config("stretch"))
    return block_proto


class CardMixin:
    @gather_metrics("card")
    def card(
        self,
        label: str,
        *,
        icon: str | None = None,
        caption: str | None = None,
        help: str | None = None,
        key: Key | None = None,
        border: bool | None = None,
        elevated: bool = False,
        width: Width = "stretch",
        height: Height = "stretch",
        theme: ThemeConfig | None = None,
    ) -> CardContainer:
        r"""Insert a titled panel container.

        A card is a panel for dashboards. It has a header with a title, an
        optional icon, caption, and help tooltip, and a body that can hold any
        elements. Cards fill the height of their row by default, so cards
        placed side by side line up. For a tile that shows a single number, use
        ``st.metric`` instead.

        To add elements to the card, use the ``with`` notation (preferred) or
        call commands directly on the returned object. To add compact controls
        or other extras to the right side of the header, write to the
        ``header_extras`` attribute of the returned object. Button-like
        widgets there use the ``"small"`` size unless you set ``size``.
        Use ``label_visibility="collapsed"`` for labeled widgets there, and
        move extra controls into an ``st.popover`` when the card is narrow.
        The slot is content-width, so a control with ``width="stretch"`` still
        sizes to its content, usually with a minimum width of ``8rem``.

        Parameters
        ----------
        label : str
            The title of the card. The label can optionally contain
            GitHub-flavored Markdown of the following types: Bold, Italics,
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

            The label is one line and ends in an ellipsis when it doesn't fit.
            A label of about 30 characters or fewer works best. Use ``caption``
            or ``help`` for longer text.

            The label is the card's accessible name, so don't leave it empty.
            To group elements without a title, use
            ``st.container(border=True)``.

        icon : str or None
            An optional emoji or icon to display before the label. This can be
            one of the following:

            - ``None`` (default): No icon is displayed.
            - A single-character emoji. For example, you can set ``icon="🚨"``
              or ``icon="🔥"``. Emoji short codes are not supported.
            - An icon from the Material Symbols library (rounded style) in the
              format ``":material/icon_name:"`` where "icon_name" is the name
              of the icon in snake case.

              For example, ``icon=":material/thumb_up:"`` will display the
              Thumb Up icon. Find additional icons in the `Material Symbols \
              <https://fonts.google.com/icons?icon.set=Material+Symbols&icon.style=Rounded>`_
              font library.

            The ``"spinner"`` value that ``st.expander`` accepts raises an
            exception for ``st.card``.

        caption : str or None
            A short line of text below the label. If this is ``None``
            (default), no caption is displayed. Use it for units, a time
            window, or a short hint.

            The caption can optionally contain GitHub-flavored Markdown of the
            same types as ``label``, and follows the same rules for
            unsupported and block-level Markdown. It shows up to two lines and
            then ends in an ellipsis.

        help : str or None
            A tooltip that appears when the user hovers over a help icon beside
            the label. If this is ``None`` (default), no tooltip is displayed.

            The tooltip can optionally contain GitHub-flavored Markdown,
            including the Markdown directives described in the ``body``
            parameter of ``st.markdown``.

        key : str or int or None
            An optional string or integer to give this element a stable
            identity. If this is ``None`` (default), the element's identity
            will be determined based on the values of the other parameters.

            Additionally, if ``key`` is provided, it will be used as a CSS
            class name prefixed with ``st-key-``. The card isn't a widget, so
            its key registers no widget state.

        border : bool or None
            Whether to show a border around the card. If this is ``None``
            (default), the card has a border unless ``elevated`` is ``True``.
            With ``border=False`` and ``elevated=False``, the card is a
            titled section with no frame and no padding, unless ``theme``
            gives it a background. Use a card without a frame inside something
            that is already framed. Set ``border=False`` for a card nested inside another card
            or inside ``st.grid(border=True)``, so the frames don't stack.

        elevated : bool
            Whether to raise the card with a drop shadow. If this is
            ``False`` (default), the card has no shadow. If this is ``True``,
            the card also paints the surrounding theme's background color. In
            dark themes, it lightens that color and adapts the surface colors
            used by elements inside the card. A ``background_color`` set in
            ``theme`` is used as is. An elevated card has no border unless you
            set ``border=True``.

            A container that scrolls, such as ``st.container(height=...)``,
            clips the shadow, so use an outlined card (``elevated=False``)
            there.

        width : "stretch", "content", or int
            The width of the card. This can be one of the following:

            - ``"stretch"`` (default): The width of the card matches the width
              of the parent container.
            - ``"content"``: The width of the card matches the width of its
              content, but doesn't exceed the width of the parent container.
            - An integer specifying the width in pixels: The card has a fixed
              width. If the specified width is greater than the width of the
              parent container, the width of the card matches the width of the
              parent container.

        height : "stretch", "content", or int
            The height of the card. Unlike ``st.container``, this defaults to
            ``"stretch"``. This can be one of the following:

            - ``"stretch"`` (default): The height of the card matches the
              height of its content or the height of the parent container,
              whichever is larger. In a horizontal container, the parent is
              the row, so cards in the same row line up. A stretch card never
              clips or scrolls its content.
            - ``"content"``: The height of the card matches the height of its
              content.
            - An integer specifying the height in pixels: The card has a fixed
              height. The header stays in place and the body scrolls if its
              content is larger than the space below the header.

            .. note::
                Use scrolling cards sparingly. If you use scrolling cards,
                avoid heights that exceed 500 pixels. Otherwise, the scroll
                surface of the card might cover the majority of the screen on
                mobile devices, which makes it hard to scroll the rest of the
                page.

        theme : dict or None
            A partial theme for this card and everything inside it. Without
            ``base``, keys you omit inherit from the enclosing theme, except
            for colors recalculated as described below. ``None`` (default)
            and ``{}`` leave the enclosing theme unchanged. This differs from
            the ``theme`` parameter of charts, where ``None`` turns off
            Streamlit's theme. A chart with ``theme="streamlit"`` inside a
            themed card uses the card's theme.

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

            Set ``base`` to ``"light"`` or ``"dark"`` to start from the page's
            theme for that mode instead of the enclosing theme. If the app has
            no theme for that mode, the card uses Streamlit's built-in theme
            for it and keeps only the app's radius, widget border, and link
            underline settings. Without ``base``, the enclosing theme's
            surface selects the mode. The ``light`` and ``dark`` keys hold
            values that apply only in that mode and override the top-level
            values. The card always keeps the enclosing theme's fonts.

            Colors, including each color in a chart palette, are hex strings
            with a leading ``#``, or ``rgb()``, ``rgba()``, ``hsl()``, or
            ``hsla()`` with comma-separated values. Radii are ``"none"``,
            ``"small"``, ``"medium"``, ``"large"``, ``"full"``, or a
            non-negative number with a ``px`` or ``rem`` unit, such as
            ``"8px"``.

            The card paints its own background only when you set
            ``background_color`` or ``base``, or when ``elevated`` is
            ``True``. A card that paints a background gets the same padding
            and rounded corners as an outlined card. An explicit
            ``background_color`` isn't lightened for elevation. If it is
            translucent, it blends with the enclosing background first.
            Dialogs and toasts aren't scoped.

            Setting a background, secondary background, or primary color also
            recalculates borders and the code-block and dataframe-header
            fills, unless you set those colors too. On an elevated card in a
            dark theme, the card surface lightens and input and code-block
            fills adapt to it, unless you set ``background_color``,
            ``secondary_background_color``, or ``code_background_color``. Make
            sure the colors you choose have enough contrast.

        Returns
        -------
        CardContainer
            A container object. Elements can be added to the card by calling
            methods on it or by using the ``with`` notation. Its
            ``header_extras`` attribute is a container for the right side of
            the card's header.

        Examples
        --------
        **Example 1: A titled card**

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st
            from numpy.random import default_rng as rng

            df = rng(0).standard_normal((12, 2))

            with st.card("Revenue", caption="Last 12 months"):
                st.line_chart(df)

        .. output::
            https://doc-card1.streamlit.app/
            height: 420px

        **Example 2: Cards that line up in a row**

        Cards stretch to the height of their row by default. Give every card
        in a row the same header fields so their charts start at the same
        height.

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st
            from numpy.random import default_rng as rng

            df = rng(0).standard_normal((30, 1))

            left, right = st.columns(2)
            with left.card("Signups", caption="Per day"):
                st.bar_chart(df)
            with right.card("Churn", caption="Per day"):
                st.write("Churn is flat this month.")

        .. output::
            https://doc-card2.streamlit.app/
            height: 420px

        **Example 3: An elevated card**

        Set ``elevated=True`` for a card with a drop shadow instead of an
        outline. Pass ``border=True`` to keep the outline too.

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            with st.card("Summary", elevated=True):
                st.metric("Active users", "1,204", "+8%")

        .. output::
            https://doc-card3.streamlit.app/
            height: 250px

        **Example 4: Header extras**

        Write compact controls to ``header_extras``, which sits on the right
        side of the header. Button-like widgets there use ``size="small"``
        unless you set ``size``.

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            with st.card("Accounts", caption="Needs review") as card:
                if card.header_extras.button("Refresh", icon=":material/refresh:"):
                    st.toast("Refreshed")
                st.write("12 accounts need review.")

        .. output::
            https://doc-card4.streamlit.app/
            height: 250px

        **Example 5: A card with its own theme**

        Use ``theme`` to change the colors of a card and everything inside it.
        Other cards keep the page theme.

        .. code-block:: python
            :filename: streamlit_app.py

            import streamlit as st

            col1, col2 = st.columns(2)
            with col1:
                with st.card("Healthy", elevated=True, theme={"primary_color": "#15803D"}):
                    st.metric("Uptime", "99.9%")
                    st.button("Details", type="primary", key="healthy")
            with col2:
                with st.card("Degraded", elevated=True, theme={"primary_color": "#C2410C"}):
                    st.metric("Uptime", "97.2%")
                    st.button("Details", type="primary", key="degraded")

        .. output::
            https://doc-card5.streamlit.app/
            height: 300px

        """
        if label is None:
            raise StreamlitMissingRequiredParameterError("label")

        label = to_str(label)
        if not label.strip():
            _LOGGER.warning(
                "`label` got an empty value. This is discouraged for accessibility "
                "reasons, because the label is the card's accessible name. Please "
                "provide a non-empty label, or use `st.container(border=True)` for "
                "an untitled group.",
                stack_info=True,
            )

        validated_icon = validate_icon_or_emoji(icon)
        if validated_icon == "spinner":
            raise StreamlitAPIException(
                'The value "spinner" is not a valid `icon` for `st.card`. '
                "Pass an emoji or a Material icon instead.",
                error_id="card-icon-spinner-not-supported",
            )

        validate_bool_arg("border", border, allow_none=True)
        validate_bool_arg("elevated", elevated)
        validate_width(width, allow_content=True)
        validate_height(height, allow_content=True)

        # An empty or whitespace-only caption or help counts as not set.
        caption_text = to_str(caption) if caption is not None else ""
        if not caption_text.strip():
            caption_text = ""
        help_text = to_help_str(help) if help is not None else ""
        if not help_text.strip():
            help_text = ""

        block_proto = BlockProto()
        block_proto.allow_empty = True
        block_proto.card.label = label
        block_proto.card.icon = validated_icon
        block_proto.card.caption = caption_text
        block_proto.card.help = help_text
        # An unset border follows elevation: elevated cards rely on the shadow.
        block_proto.card.border = (not elevated) if border is None else border
        block_proto.card.elevated = elevated
        block_proto.width_config.CopyFrom(get_width_config(width))
        block_proto.height_config.CopyFrom(get_height_config(height))

        # Serialize before registering the key, so an invalid theme doesn't leave the
        # key registered. Always set, even when empty, so adding or removing a theme
        # on a rerun doesn't remount the card's contents.
        block_proto.theme.CopyFrom(serialize_theme_override(theme))

        maybe_key = to_key(key)
        if maybe_key:
            block_proto.id = compute_and_register_element_id(
                "card", user_key=maybe_key, dg=None, key_as_main_identity=False
            )

        card_dg = self.dg._block(
            block_proto,
            agent_props=agent_spec.block(
                "card",
                label=label,
                icon=validated_icon or None,
                caption=caption_text or None,
                help=help_text or None,
                key=maybe_key,
            ),
        )

        # The body is always child 0 and the header slot is always child 1, so
        # writing the slot does not shift the body. The agent API treats both
        # blocks as transparent and reports their elements as the card's children.
        slot_agent_props = agent_spec.block("container", transparent=True)
        body = cast(
            "CardContainer",
            card_dg._block(
                _body_proto(),
                dg_type=get_dg_singleton_instance().card_container_cls,
                agent_props=slot_agent_props,
            ),
        )
        body._header_extras = card_dg._block(
            _header_extras_proto(),
            agent_props=slot_agent_props,
        )
        return body

    @property
    def dg(self) -> DeltaGenerator:
        return cast("DeltaGenerator", self)
