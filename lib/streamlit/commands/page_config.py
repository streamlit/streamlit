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

import math
import numbers
import random
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from textwrap import dedent
from typing import TYPE_CHECKING, Any, Final, Literal, TypeAlias, cast

from streamlit.elements.lib.image_utils import AtomicImage, image_to_url
from streamlit.elements.lib.layout_utils import LayoutConfig
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidParameterTypeError,
    StreamlitInvalidURLError,
    StreamlitValueError,
)
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg as ForwardProto
from streamlit.proto.PageConfig_pb2 import PageConfig as PageConfigProto
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx
from streamlit.string_util import is_emoji, validate_material_icon
from streamlit.time_util import time_to_seconds
from streamlit.url_util import is_url

if TYPE_CHECKING:
    from typing import TypeGuard

GET_HELP_KEY: Final = "get help"
REPORT_A_BUG_KEY: Final = "report a bug"
ABOUT_KEY: Final = "about"
_VALID_SIDEBAR_STATE_VALUES: Final = [
    "'auto'",
    "'expanded'",
    "'collapsed'",
    "'locked'",
    "a positive integer (width in pixels)",
]
_MENU_ITEM_URL_PROTOCOLS: Final = ("http", "https", "mailto")
_MIN_RUN_EVERY_SECONDS: Final[float] = 1.0


class _RunEveryNotSpecified:
    """Sentinel for an omitted ``st.set_page_config`` ``run_every``.

    Distinguishes an omitted ``run_every`` (leave the current run's setting
    unchanged) from an explicit ``run_every=None`` (disable auto-rerun).
    The ``repr`` keeps ``help(st.set_page_config)`` readable.
    """

    def __repr__(self) -> str:
        return "<unset>"


_RUN_EVERY_UNSET: Final[float] = cast("float", _RunEveryNotSpecified())

PageIcon: TypeAlias = AtomicImage | str
Layout: TypeAlias = Literal["centered", "wide"]
InitialSideBarState: TypeAlias = (
    Literal["auto", "expanded", "collapsed", "locked"] | int
)
_GetHelp: TypeAlias = Literal["Get help", "Get Help", "get help"]
_ReportABug: TypeAlias = Literal["Report a bug", "report a bug"]
_About: TypeAlias = Literal["About", "about"]
MenuKey: TypeAlias = Literal[_GetHelp, _ReportABug, _About]
MenuItems: TypeAlias = Mapping[MenuKey, str | None]

RANDOM_EMOJIS: Final = list(
    "🔥™🎉🚀🌌💣✨🌙🎆🎇💥🤩🤙🌛🤘⬆💡🤪🥂⚡💨🌠🎊🍿😛🔮🤟🌃🍃🍾💫▪🌴🎈🎬🌀🎄😝☔⛽🍂💃😎🍸🎨🥳☀😍🅱🌞😻🌟😜💦💅🦄😋😉👻🍁🤤👯🌻‼🌈👌🎃💛😚🔫🙌👽🍬🌅☁🍷👭☕🌚💁👅🥰🍜😌🎥🕺❕🧡☄💕🍻✅🌸🚬🤓🍹®☺💪😙☘🤠✊🤗🍵🤞😂💯😏📻🎂💗💜🌊❣🌝😘💆🤑🌿🦋😈⛄🚿😊🌹🥴😽💋😭🖤🙆👐⚪💟☃🙈🍭💻🥀🚗🤧🍝💎💓🤝💄💖🔞⁉⏰🕊🎧☠♥🌳🏾🙉⭐💊🍳🌎🙊💸❤🔪😆🌾✈📚💀🏠✌🏃🌵🚨💂🤫🤭😗😄🍒👏🙃🖖💞😅🎅🍄🆓👉💩🔊🤷⌚👸😇🚮💏👳🏽💘💿💉👠🎼🎶🎤👗❄🔐🎵🤒🍰👓🏄🌲🎮🙂📈🚙📍😵🗣❗🌺🙄👄🚘🥺🌍🏡♦💍🌱👑👙☑👾🍩🥶📣🏼🤣☯👵🍫➡🎀😃✋🍞🙇😹🙏👼🐝⚫🎁🍪🔨🌼👆👀😳🌏📖👃🎸👧💇🔒💙😞⛅🏻🍴😼🗿🍗♠🦁✔🤖☮🐢🐎💤😀🍺😁😴📺☹😲👍🎭💚🍆🍋🔵🏁🔴🔔🧐👰☎🏆🤡🐠📲🙋📌🐬✍🔑📱💰🐱💧🎓🍕👟🐣👫🍑😸🍦👁🆗🎯📢🚶🦅🐧💢🏀🚫💑🐟🌽🏊🍟💝💲🐍🍥🐸☝♣👊⚓❌🐯🏈📰🌧👿🐳💷🐺📞🆒🍀🤐🚲🍔👹🙍🌷🙎🐥💵🔝📸⚠❓🎩✂🍼😑⬇⚾🍎💔🐔⚽💭🏌🐷🍍✖🍇📝🍊🐙👋🤔🥊🗽🐑🐘🐰💐🐴♀🐦🍓✏👂🏴👇🆘😡🏉👩💌😺✝🐼🐒🐶👺🖕👬🍉🐻🐾⬅⏬▶👮🍌♂🔸👶🐮👪⛳🐐🎾🐕👴🐨🐊🔹©🎣👦👣👨👈💬⭕📹📷"
)


def _lower_clean_dict_keys(dict: MenuItems) -> dict[str, Any]:
    return {str(k).lower().strip(): v for k, v in dict.items()}


def _get_favicon_string(page_icon: PageIcon) -> str:
    """Return the string to pass to the frontend to have it show
    the given PageIcon.

    If page_icon is a string that looks like an emoji (or an emoji shortcode),
    we return it as-is. Otherwise we use `image_to_url` to return a URL.

    (If `image_to_url` raises a `StreamlitAPIException`, re-raise it. If it
    raises any other error and page_icon is a string, return the unmodified
    page_icon string instead, which keeps emoji shortcodes working.)
    """

    # Choose a random emoji.
    if page_icon == "random":
        return get_random_emoji()

    # If page_icon is an emoji, return it as is.
    if isinstance(page_icon, str) and is_emoji(page_icon):
        return f"emoji:{page_icon}"

    if isinstance(page_icon, str) and page_icon.startswith(":material"):
        return validate_material_icon(page_icon)

    # Convert Path to string if necessary
    if isinstance(page_icon, Path):
        page_icon = str(page_icon)

    # Fall back to image_to_url.
    try:
        return image_to_url(
            page_icon,
            layout_config=LayoutConfig(
                width="stretch"
            ),  # Always use full width for favicons
            clamp=False,
            channels="RGB",
            output_format="auto",
            image_id="favicon",
        )
    except StreamlitAPIException:
        # Streamlit rejected this image, so show why instead of falling back
        # to the string.
        raise
    except Exception:
        if isinstance(page_icon, str):
            # This fall-thru handles emoji shortcode strings (e.g. ":shark:"),
            # which aren't valid filenames and so will cause an Exception from
            # `image_to_url`.
            return page_icon
        raise


def _resolve_run_every(run_every: int | float | timedelta | str) -> float:
    """Validate and convert a non-``None`` ``run_every`` value to seconds."""
    # Reject bool and numpy.timedelta64 (which subclasses np.signedinteger and
    # therefore matches numbers.Real) without eagerly importing NumPy.
    is_numpy_timedelta64 = (
        type(run_every).__name__ == "timedelta64"
        and type(run_every).__module__ == "numpy"
    )
    if (
        isinstance(run_every, bool)
        or is_numpy_timedelta64
        or not isinstance(run_every, (numbers.Real, timedelta, str))
    ):
        raise StreamlitInvalidParameterTypeError(
            "run_every",
            type(run_every).__name__,
            ["int", "float", "timedelta", "str", "None"],
        )

    seconds = float(time_to_seconds(run_every))
    is_finite = math.isfinite(seconds)
    if not is_finite or seconds < _MIN_RUN_EVERY_SECONDS:
        resolved_suffix = (
            f" ({seconds:g}s)"
            if is_finite and isinstance(run_every, (timedelta, str))
            else ""
        )
        raise StreamlitValueError(
            "run_every",
            ["a duration of at least 1 second", "None"],
            detail=(
                f"Got {run_every!r}{resolved_suffix}. "
                "Pass `run_every=None` to disable auto-rerun."
            ),
        )

    return seconds


@gather_metrics("set_page_config")
def set_page_config(
    page_title: str | None = None,
    page_icon: PageIcon | None = None,
    layout: Layout | None = None,
    initial_sidebar_state: InitialSideBarState | None = None,
    menu_items: MenuItems | None = None,
    *,
    run_every: int | float | timedelta | str | None = _RUN_EVERY_UNSET,
) -> None:
    """
    Configure the default settings of the page.

    This command can be called multiple times in a script run to dynamically
    change the page configuration. The calls are additive, with each successive
    call overriding only the parameters that are specified.

    Parameters
    ----------
    page_title: str or None
        The page title, shown in the browser tab. If this is ``None``
        (default), the page title is inherited from the previous call of
        ``st.set_page_config``. If this is ``None`` and no previous call
        exists, the page title is inferred from the page source.

        If a page source is a Python file, its inferred title is derived from
        the filename. If a page source is a callable object, its inferred title
        is derived from the callable's name.

    page_icon : Anything supported by st.image (except list), str, or None
        The page favicon. If ``page_icon`` is ``None`` (default), the page icon
        is inherited from the previous call of ``st.set_page_config``. If this
        is ``None`` and no previous call exists, the favicon is a monochrome
        Streamlit logo.

        In addition to the types supported by |st.image|_ (except list), the
        following strings are valid:

        - A single-character emoji. For example, you can set ``page_icon="🦈"``.

        - An emoji short code. For example, you can set ``page_icon=":shark:"``.
          For a list of all supported codes, see
          https://share.streamlit.io/streamlit/emoji-shortcodes.

        - The string literal, ``"random"``. You can set ``page_icon="random"``
          to set a random emoji from the supported list above.

        - An icon from the Material Symbols library (rounded style) in the
          format ``":material/icon_name:"`` where "icon_name" is the name
          of the icon in snake case.

          For example, ``page_icon=":material/thumb_up:"`` will display the
          Thumb Up icon. Find additional icons in the `Material Symbols \
          <https://fonts.google.com/icons?icon.set=Material+Symbols&icon.style=Rounded>`_
          font library.

        .. note::
            Colors are not supported for Material icons. When you use a
            Material icon for favicon, it will be black, regardless of browser
            theme.

        .. |st.image| replace:: ``st.image``
        .. _st.image: https://docs.streamlit.io/develop/api-reference/media/st.image

    layout: "centered", "wide", or None
        Layout of the page content. The following layouts are supported:

        - ``None`` (default): The page layout is inherited from the previous
          call of ``st.set_page_config``. If no previous call exists, the page
          layout is ``"centered"``.
        - ``"centered"``: Page elements are constrained to a centered column of
          fixed width.
        - ``"wide"``: Page elements use the entire screen width.

    initial_sidebar_state: "auto", "expanded", "collapsed", "locked", int, or None
        Initial state of the sidebar. The following states are supported:

        - ``None`` (default): The sidebar state is inherited from the previous
          call of ``st.set_page_config``. If no previous call exists, the
          sidebar state is ``"auto"``.
        - ``"auto"``: The sidebar is hidden on small devices and shown
          otherwise.
        - ``"expanded"``: The sidebar is shown initially.
        - ``"collapsed"``: The sidebar is hidden initially.
        - ``"locked"``: On desktop, the sidebar is expanded with all collapse
          controls hidden so users cannot close it. On narrow/mobile
          viewports the lock degrades gracefully: the sidebar starts
          collapsed and can be toggled to avoid covering the main content.
        - ``int``: The sidebar will use ``"auto"`` behavior but start with the
          specified width in pixels. The width must be between 200 and 600
          pixels, inclusive.

        In most cases, ``"auto"`` provides the best user experience across
        devices of different sizes.

    menu_items: dict
        Configure the menu that appears on the top-right side of this app.
        The keys in this dict denote the menu item to configure. The following
        keys can have string or ``None`` values:

        - "Get help": The URL this menu item should point to.
        - "Report a Bug": The URL this menu item should point to.
        - "About": A markdown string to show in the About dialog.

        A URL may also refer to an email address e.g. ``mailto:john@example.com``.

        If you do not include a key, its menu item will be hidden (unless it
        was set by a previous call to ``st.set_page_config``). To remove an
        item that was specified in a previous call to ``st.set_page_config``,
        set its value to ``None`` in the dictionary.

    run_every: int, float, timedelta, str, or None
        The time interval between automatic full-page reruns. This can be one
        of the following:

        - ``None``: Disables automatic full-page reruns. This is also the
          behavior when no ``st.set_page_config`` call in a full app rerun
          sets ``run_every``.
        - An ``int`` or ``float`` specifying the interval in seconds.
        - A string specifying the time in a format supported by `Pandas'
          Timedelta constructor <https://pandas.pydata.org/docs/reference/api/pandas.Timedelta.html>`_,
          e.g. ``"5s"``, ``"1m"``, ``"1.5 days"``, or ``"1h23s"``.
        - A ``timedelta`` object from `Python's built-in datetime library
          <https://docs.python.org/3/library/datetime.html#timedelta-objects>`_,
          e.g. ``timedelta(seconds=30)``.

        Unlike ``@st.fragment``, the interval must be finite and at least
        1 second. Shorter or non-finite intervals, including ``0``, raise a
        ``StreamlitAPIException``. To disable auto-rerun, pass ``None``.

        The countdown starts when each full app rerun finishes, and any full
        app rerun—including one triggered by a user interaction—restarts it.

        Streamlit re-derives the interval on every full app rerun:

        - Within a script run, the last call that passes ``run_every`` wins.
          Calls that omit it leave the setting unchanged.
        - If no call passes ``run_every`` during a full app rerun,
          auto-rerun stops. With ``st.navigation``, a call in the entrypoint
          file applies to every page, while a call in a page's own script
          stops applying when the user navigates away.
        - Fragment reruns keep the current timer unless the fragment itself
          calls ``st.set_page_config(run_every=...)``.
        - Stopping the app stops auto-rerun until the next full app rerun.

        For more targeted updates, prefer |st.fragment|_ with ``run_every``.
        Page-level ``run_every`` re-executes the entire script and re-renders
        the whole page on every tick, so wrap only the live section in a
        fragment when the rest of the page does not need to refresh. You can
        also combine both: use page-level ``run_every`` for an overall refresh
        and a faster ``@st.fragment(run_every=...)`` for a hot section.

        .. note::
            - Auto-rerun skips ticks while an ``st.dialog`` is open, so a
              rerun can't disrupt it. The first tick after the dialog closes
              reruns the page.
            - Because each tick is a full-page rerun, an automatic tick does
              not pause for an unsubmitted top-level ``st.form`` and can
              disrupt or reset in-progress form edits. For multi-step form
              flows, prefer scoping live updates to
              ``@st.fragment(run_every=...)`` or pausing auto-refresh with
              ``run_every=None``.
            - Auto-rerun uses a browser timer, which browsers throttle in
              inactive or background tabs and cap at ~24.8 days (the 32-bit
              millisecond limit).

        .. |st.fragment| replace:: ``@st.fragment``
        .. _st.fragment: https://docs.streamlit.io/develop/api-reference/execution-flow/st.fragment

    Examples
    --------
    >>> import streamlit as st
    >>>
    >>> st.set_page_config(
    ...     page_title="Ex-stream-ly Cool App",
    ...     page_icon="🧊",
    ...     layout="wide",
    ...     initial_sidebar_state="expanded",
    ...     menu_items={
    ...         'Get Help': 'https://www.extremelycoolapp.com/help',
    ...         'Report a bug': "https://www.extremelycoolapp.com/bug",
    ...         'About': "# This is a header. This is an *extremely* cool app!"
    ...     }
    ... )

    You can combine page-level ``run_every`` with ``@st.fragment(run_every=...)``
    to refresh the whole page on a slower schedule while updating a single
    section more frequently:

    >>> import time
    >>> import streamlit as st
    >>>
    >>> st.set_page_config(page_title="Live Dashboard", run_every="60s")
    >>>
    >>> @st.fragment(run_every="2s")
    ... def live_ticker():
    ...     st.metric("Last ticker update", time.strftime("%H:%M:%S"))
    >>>
    >>> live_ticker()
    >>> st.caption(f"Full page refreshed at {time.strftime('%H:%M:%S')}")
    """

    msg = ForwardProto()

    if page_title is not None:
        msg.page_config_changed.title = page_title

    if page_icon is not None:
        msg.page_config_changed.favicon = _get_favicon_string(page_icon)

    pb_layout: PageConfigProto.Layout.ValueType
    if layout == "centered":
        pb_layout = PageConfigProto.CENTERED
    elif layout == "wide":
        pb_layout = PageConfigProto.WIDE
    elif layout is None:
        # Allows for multiple (additive) calls to set_page_config
        pb_layout = PageConfigProto.LAYOUT_UNSET
    else:
        # Note: Pylance incorrectly notes this error as unreachable
        raise StreamlitValueError("layout", ["'centered'", "'wide'"])

    msg.page_config_changed.layout = pb_layout

    pb_sidebar_state: PageConfigProto.SidebarState.ValueType
    if initial_sidebar_state == "auto":
        pb_sidebar_state = PageConfigProto.AUTO
    elif initial_sidebar_state == "expanded":
        pb_sidebar_state = PageConfigProto.EXPANDED
    elif initial_sidebar_state == "collapsed":
        pb_sidebar_state = PageConfigProto.COLLAPSED
    elif initial_sidebar_state == "locked":
        pb_sidebar_state = PageConfigProto.LOCKED
    elif initial_sidebar_state is None:
        # Allows for multiple (additive) calls to set_page_config
        pb_sidebar_state = PageConfigProto.SIDEBAR_UNSET
    elif isinstance(initial_sidebar_state, int):
        # Integer values set the sidebar width and use AUTO state
        if initial_sidebar_state <= 0:
            raise StreamlitValueError(
                "initial_sidebar_state",
                _VALID_SIDEBAR_STATE_VALUES,
                detail=f"Got {initial_sidebar_state}.",
            )
        pb_sidebar_state = PageConfigProto.AUTO
        msg.page_config_changed.initial_sidebar_width.pixel_width = (
            initial_sidebar_state
        )
    else:
        # Note: Pylance incorrectly notes this error as unreachable
        raise StreamlitValueError(
            "initial_sidebar_state",
            _VALID_SIDEBAR_STATE_VALUES,
            detail=f"Got {initial_sidebar_state!r}.",
        )

    msg.page_config_changed.initial_sidebar_state = pb_sidebar_state

    if menu_items is not None:
        lowercase_menu_items = cast("MenuItems", _lower_clean_dict_keys(menu_items))
        validate_menu_items(lowercase_menu_items)
        menu_items_proto = msg.page_config_changed.menu_items
        set_menu_items_proto(lowercase_menu_items, menu_items_proto)

    resolved_run_every: float | None = None
    has_run_every = run_every is not _RUN_EVERY_UNSET
    if has_run_every:
        if run_every is None:
            # 0.0 signals an explicit disable (run_every=None) to the frontend.
            msg.page_config_changed.run_every = 0.0
        else:
            resolved_run_every = _resolve_run_every(run_every)
            msg.page_config_changed.run_every = resolved_run_every

    ctx = get_script_run_ctx()
    if ctx is None:
        return
    if has_run_every and ctx.gather_usage_stats:
        ctx.shared.set_page_run_every_seconds(resolved_run_every)
    ctx.enqueue(msg)


def get_random_emoji() -> str:
    # TODO: fix the random seed with a hash of the user's app code, for stability?
    return random.choice(RANDOM_EMOJIS)  # noqa: S311


def set_menu_items_proto(
    lowercase_menu_items: MenuItems, menu_items_proto: PageConfigProto.MenuItems
) -> None:
    if GET_HELP_KEY in lowercase_menu_items:
        get_help_url = lowercase_menu_items[GET_HELP_KEY]
        if get_help_url is not None:
            menu_items_proto.get_help_url = get_help_url
        else:
            menu_items_proto.hide_get_help = True

    if REPORT_A_BUG_KEY in lowercase_menu_items:
        report_a_bug_url = lowercase_menu_items[REPORT_A_BUG_KEY]
        if report_a_bug_url is not None:
            menu_items_proto.report_a_bug_url = report_a_bug_url
        else:
            menu_items_proto.hide_report_a_bug = True

    if ABOUT_KEY in lowercase_menu_items:
        if lowercase_menu_items[ABOUT_KEY] is not None:
            menu_items_proto.about_section_md = dedent(
                lowercase_menu_items[ABOUT_KEY] or ""
            )
        else:
            # For multiple calls to set_page_config, clears previously set about markdown
            menu_items_proto.clear_about_md = True


def validate_menu_items(menu_items: MenuItems) -> None:
    for k, v in menu_items.items():
        if not valid_menu_item_key(k):
            raise StreamlitValueError(
                "menu_items",
                ["'Get help'", "'Report a bug'", "'About'"],
                detail=f"`{k}` is not a supported menu item key.",
            )
        if v is not None and k != ABOUT_KEY and not is_url(v, _MENU_ITEM_URL_PROTOCOLS):
            raise StreamlitInvalidURLError(v, _MENU_ITEM_URL_PROTOCOLS)


def valid_menu_item_key(key: str) -> TypeGuard[MenuKey]:
    return key in {GET_HELP_KEY, REPORT_A_BUG_KEY, ABOUT_KEY}
