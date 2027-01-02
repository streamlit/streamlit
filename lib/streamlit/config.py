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

"""Loads the configuration data."""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import secrets
import threading
from collections import OrderedDict
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final, Literal
from urllib.parse import urlsplit

from streamlit import byte_util, config_util, development, env_util, file_util, util
from streamlit.config_option import ConfigOption
from streamlit.errors import StreamlitAPIException, StreamlitInvalidThemeSectionError
from streamlit.signal_util import Signal

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

# Config System Global State #

# Descriptions of each of the possible config sections.
# (We use OrderedDict to make the order in which sections are declared in this
# file be the same order as the sections appear with `streamlit config show`)
_section_descriptions: OrderedDict[str, str] = OrderedDict(
    _test="Special test section just used for unit tests."
)

# Ensures that we don't try to get or set config options when config.toml files
# change so are re-parsed.
_config_lock = threading.RLock()

# Stores config options with their default values (or None if they don't have
# a default) before they are updated with values from config.toml files, flags
# to `streamlit run`, etc. Note that this and _config_options below are
# OrderedDicts to ensure stable ordering when printed using
# `streamlit config show`.
_config_options_template: dict[str, ConfigOption] = OrderedDict()

# Stores the current state of config options.
_config_options: dict[str, ConfigOption] | None = None

# Stores the path to the main script. This is used to
# resolve config and secret files relative to the main script:
_main_script_path: str | None = None

# Stores the server mode for metrics tracking.
# Possible values:
# - "starlette-managed": Starlette server managed by Streamlit (streamlit run CLI)
# - "starlette-app": st.App started via streamlit run
# - "starlette-app-direct": st.App started via App.run()
# - "asgi-server": st.App with external ASGI server (uvicorn, gunicorn, etc.)
# - "asgi-mounted": st.App mounted on another ASGI framework (FastAPI, Starlette)
_server_mode: (
    Literal[
        "starlette-managed",
        "starlette-app",
        "starlette-app-direct",
        "asgi-server",
        "asgi-mounted",
    ]
    | None
) = None

# Indicates that a config option was defined by the user.
_USER_DEFINED: Final = "<user defined>"

# Indicates that a config option was defined either in an environment variable
# or via command-line flag.
_DEFINED_BY_FLAG: Final = "command-line argument or environment variable"

# Indicates that a config option was defined in an environment variable
_DEFINED_BY_ENV_VAR: Final = "environment variable"

_LOGGER: Final = logging.getLogger(__name__)


class ShowErrorDetailsConfigOptions(StrEnum):
    """Valid options for the "client.showErrorDetails" config."""

    FULL = "full"
    STACKTRACE = "stacktrace"
    TYPE = "type"
    NONE = "none"

    @staticmethod
    def is_true_variation(val: str | bool) -> bool:
        return val in {"true", "True", True}

    @staticmethod
    def is_false_variation(val: str | bool) -> bool:
        return val in {"false", "False", False}

        # Config options can be set from several places including the command-line and
        # the user's script. Legacy config options (true/false) will have type string
        # when set via command-line and bool when set via user script
        # (e.g. st.set_option("client.showErrorDetails", False)).


class CustomThemeCategories(StrEnum):
    """Theme categories that can be set with custom theme config."""

    SIDEBAR = "sidebar"
    LIGHT = "light"
    DARK = "dark"
    LIGHT_SIDEBAR = "light.sidebar"
    DARK_SIDEBAR = "dark.sidebar"


def set_option(key: str, value: Any, where_defined: str = _USER_DEFINED) -> None:
    """Set config option.

    Run `streamlit config show` in the terminal to see all available options.

    This is an internal API. The public `st.set_option` API is implemented
    in `set_user_option`.

    Parameters
    ----------
    key : str
        The config option key of the form "section.optionName". To see all
        available options, run `streamlit config show` on a terminal.

    value
        The new value to assign to this config option.

    where_defined : str
        Tells the config system where this was set.
    """
    with _config_lock:
        # Ensure that our config files have been parsed.
        get_config_options()
        _set_option(key, value, where_defined)


def set_user_option(key: str, value: Any) -> None:
    """Set a configuration option.

    Currently, only ``client`` configuration options can be set within the
    script itself:

        - ``client.showErrorDetails``
        - ``client.disableDataExport``
        - ``client.showSidebarNavigation``
        - ``client.toolbarMode``

    Calling ``st.set_option`` with any other option will raise a
    ``StreamlitAPIException``. When changing a configuration option in a
    running app, you may need to trigger a rerun after changing the option to
    see the effects.

    Run ``streamlit config show`` in a terminal to see all available options.

    Parameters
    ----------
    key : str
        The config option key of the form "section.optionName". To see all
        available options, run ``streamlit config show`` in a terminal.

    value
        The new value to assign to this config option.

    Examples
    --------
    >>> import streamlit as st
    >>>
    >>> st.set_option("client.showErrorDetails", True)

    """
    try:
        opt = _config_options_template[key]
    except KeyError as ke:
        raise StreamlitAPIException(
            f"Unrecognized config option: {key}",
            error_id="unrecognized-config-option",
        ) from ke
    # Allow e2e tests to set any option
    if opt.scriptable:
        set_option(key, value)
        return

    raise StreamlitAPIException(
        f"{key} cannot be set on the fly. Set as command line option, e.g. "
        f"streamlit run script.py --{key}, or in config.toml instead.",
        error_id="config-option-not-scriptable",
    )


def get_option(key: str) -> Any:
    """Return the current value of a given Streamlit configuration option.

    Run ``streamlit config show`` in a terminal to see all available options.

    Parameters
    ----------
    key : str
        The config option key of the form "section.optionName". To see all
        available options, run ``streamlit config show`` in a terminal.

    Examples
    --------
    >>> import streamlit as st
    >>>
    >>> color = st.get_option("theme.primaryColor")

    """
    with _config_lock:
        config_options = get_config_options()

        if key not in config_options:
            raise RuntimeError(f'Config key "{key}" not defined.')
        return config_options[key].value


def get_options_for_section(section: str) -> dict[str, Any]:
    """Get all of the config options for the given section.

    Run `streamlit config show` in the terminal to see all available options.

    Parameters
    ----------
    section : str
        The name of the config section to fetch options for.

    Returns
    -------
    dict[str, Any]
        A dict mapping the names of the options in the given section (without
        the section name as a prefix) to their values.
    """
    with _config_lock:
        config_options = get_config_options()

        options_for_section = {}
        for option in config_options.values():
            if option.section == section:
                options_for_section[option.name] = option.value
        return options_for_section


def _create_section(section: str, description: str) -> None:
    """Create a config section and store it globally in this module."""
    if section in _section_descriptions:
        raise RuntimeError(f'Cannot define section "{section}" twice.')
    _section_descriptions[section] = description


def _create_option(
    key: str,
    description: str | None = None,
    default_val: Any | None = None,
    scriptable: bool = False,
    visibility: str = "visible",
    deprecated: bool = False,
    deprecation_text: str | None = None,
    expiration_date: str | None = None,
    replaced_by: str | None = None,
    type_: type = str,
    sensitive: bool = False,
    multiple: bool = False,
) -> ConfigOption:
    '''Create a ConfigOption and store it globally in this module.

    There are two ways to create a ConfigOption:

        (1) Simple, constant config options are created as follows:

            _create_option('section.optionName',
                description = 'Put the description here.',
                default_val = 12345)

        (2) More complex, programmable config options use decorator syntax to
        resolve their values at runtime:

            @_create_option('section.optionName')
            def _section_option_name():
                """Put the description here."""
                return 12345

    To achieve this sugar, _create_option() returns a *callable object* of type
    ConfigObject, which then decorates the function.

    NOTE: ConfigObjects call their evaluation functions *every time* the option
    is requested. To prevent this, use the `streamlit.util.memoize` decorator as
    follows:

            @_create_option('section.memoizedOptionName')
            @util.memoize
            def _section_memoized_option_name():
                """Put the description here."""

                (This function is only called once.)
                """
                return 12345

    '''
    option = ConfigOption(
        key,
        description=description,
        default_val=default_val,
        scriptable=scriptable,
        visibility=visibility,
        deprecated=deprecated,
        deprecation_text=deprecation_text,
        expiration_date=expiration_date,
        replaced_by=replaced_by,
        type_=type_,
        sensitive=sensitive,
        multiple=multiple,
    )
    if option.section not in _section_descriptions:
        raise RuntimeError(
            f'Section "{option.section}" must be one of {", ".join(_section_descriptions.keys())}.'
        )
    if key in _config_options_template:
        raise RuntimeError(f'Cannot define option "{key}" twice.')
    _config_options_template[key] = option
    return option


def _create_theme_options(
    name: str,
    categories: list[Literal["theme"] | CustomThemeCategories],
    description: str | None = None,
    default_val: Any | None = None,
    visibility: str = "visible",
    type_: type = str,
) -> None:
    """
    Create ConfigOption(s) for a theme-related config option and store it globally in
    this module.

    The same config option can be supported for multiple categories, e.g. "theme"
    and "theme.sidebar".
    """
    # Handle creation of the main theme config sections (e.g. theme, theme.sidebar, theme.light, theme.dark)
    # as well as the nested subsections (e.g. theme.light.sidebar, theme.dark.sidebar)
    for cat in categories:
        section = (
            f"theme.{cat.value}" if isinstance(cat, CustomThemeCategories) else cat
        )

        _create_option(
            f"{section}.{name}",
            description=description,
            default_val=default_val,
            visibility=visibility,
            type_=type_,
            scriptable=False,
            deprecated=False,
            deprecation_text=None,
            expiration_date=None,
            replaced_by=None,
            sensitive=False,
        )


def _delete_option(key: str) -> None:
    """Remove a ConfigOption by key from the global store.

    Only for use in testing.
    """
    if _config_options is None:  # pragma: no cover - defensive
        raise RuntimeError(
            "_config_options should always be populated here. This should never happen."
        )

    try:
        del _config_options_template[key]
        del _config_options[key]
    except Exception:  # noqa: S110
        # We don't care if the option already doesn't exist.
        pass


# Config Section: Global #

_create_section("global", "Global options that apply across all of Streamlit.")


_create_option(
    "global.disableWidgetStateDuplicationWarning",
    description="""
        By default, Streamlit logs a warning when a widget has a default value
        and the script body also sets its value through `st.session_state`.
        Values set in widget callbacks don't trigger this warning.

        If you'd like to turn off this warning, set this to True.
    """,
    default_val=False,
    type_=bool,
)


_create_option(
    "global.showWarningOnDirectExecution",
    description="""
        If True, will show a warning when you run a Streamlit-enabled script
        via "python my_script.py".
    """,
    default_val=True,
    type_=bool,
)


@_create_option("global.developmentMode", visibility="hidden", type_=bool)
@util.memoize
def _global_development_mode() -> bool:
    """Are we in development mode.

    This option defaults to True if and only if Streamlit wasn't installed
    normally.
    """
    return (
        not env_util.is_pex()
        and "site-packages" not in __file__
        and "dist-packages" not in __file__
        and "__pypackages__" not in __file__
    )


_create_option(
    "global.e2eTest",
    description="Are we in an e2e (playwright) test? Set automatically when our e2e tests are running.",
    visibility="hidden",
    default_val=False,
    type_=bool,
)

_create_option(
    "global.unitTest",
    description="Are we in a unit test?",
    visibility="hidden",
    default_val=False,
    type_=bool,
)

_create_option(
    "global.appTest",
    description="Are we in an app test? Set automatically when the AppTest framework is running",
    visibility="hidden",
    default_val=False,
    type_=bool,
)

_create_option(
    "global.suppressDeprecationWarnings",
    description="Hide deprecation warnings in the streamlit app.",
    visibility="hidden",
    default_val=False,
    type_=bool,
)

_create_option(
    "global.minCachedMessageSize",
    description="""
        Only cache ForwardMsgs that are greater than or equal to this minimum.
    """,
    visibility="hidden",
    default_val=10 * 1e3,
    type_=float,
)  # 10k

_create_option(
    "global.maxCachedMessageAge",
    description="""
        Expire cached ForwardMsgs whose age is greater than this
        value. A message's age is defined by how many times its script has
        finished running since the message has been accessed.
    """,
    visibility="hidden",
    default_val=2,
    type_=int,
)


# Config Section: Logger #
_create_section("logger", "Settings to customize Streamlit log messages.")


@_create_option("logger.level", type_=str)
def _logger_log_level() -> str:
    """Level of logging for Streamlit's internal logger: "error", "warning",
    "info", or "debug".

    Default: "info"
    """
    if get_option("global.developmentMode"):
        return "debug"
    return "info"


@_create_option("logger.messageFormat", type_=str)
def _logger_message_format() -> str:
    """String format for logging messages. If logger.datetimeFormat is set,
    logger messages will default to `%(asctime)s.%(msecs)03d %(message)s`.

    See Python's documentation for available attributes:
    https://docs.python.org/3/library/logging.html#formatter-objects

    Default: "%(asctime)s %(message)s"
    """
    if get_option("global.developmentMode"):
        from streamlit.logger import DEFAULT_LOG_MESSAGE

        return DEFAULT_LOG_MESSAGE
    return "%(asctime)s %(message)s"


@_create_option(
    "logger.enableRich",
    visibility="hidden",
    type_=bool,
    scriptable=True,
)
@util.memoize
def _logger_enable_rich() -> bool:
    """
    Controls whether uncaught app exceptions are logged via the rich library.

    If True and if rich is installed, exception tracebacks will be logged with
    syntax highlighting and formatting. Rich tracebacks are easier to read and
    show more code than standard Python tracebacks.

    If set to False, the default Python traceback formatting will be used.

    Defaults to True if rich is installed, False otherwise.
    """
    try:
        import rich  # noqa: F401

        # Rich is importable, activate rich logging.
        return True
    except Exception:
        # We are extra broad in catching exceptions here because we don't want
        # that this causes Streamlit to crash if there is any unexpected
        # exception thrown by the import
        return False


_create_option(
    "logger.hideWelcomeMessage",
    description="""
        If True, hides the welcome message that is normally printed when
        starting a Streamlit server. This includes the "Welcome to Streamlit"
        or "You can now view your Streamlit app in your browser" message,
        along with the Local URL, Network URL, and External URL information.

        This is useful in hosted environments where these messages may be
        misleading or inactionable.
    """,
    visibility="hidden",
    default_val=False,
    type_=bool,
)


# Config Section: Client #

_create_section("client", "Settings for scripts that use Streamlit.")


_create_option(
    "client.showErrorDetails",
    description="""
        Controls whether uncaught app exceptions and deprecation warnings
        are displayed in the browser. This can be one of the following:

        - "full"       : In the browser, Streamlit displays app deprecation
                         warnings and exceptions, including exception types,
                         exception messages, and associated tracebacks.
        - "stacktrace" : In the browser, Streamlit displays exceptions,
                         including exception types, generic exception messages,
                         and associated tracebacks. Deprecation warnings and
                         full exception messages will only print to the
                         console.
        - "type"       : In the browser, Streamlit displays exception types and
                         generic exception messages. Deprecation warnings, full
                         exception messages, and associated tracebacks only
                         print to the console.
        - "none"       : In the browser, Streamlit displays generic exception
                         messages. Deprecation warnings, full exception
                         messages, associated tracebacks, and exception types
                         will only print to the console.
        - True         : This is deprecated. Streamlit displays "full"
                         error details.
        - False        : This is deprecated. Streamlit displays "stacktrace"
                         error details.
    """,
    default_val=ShowErrorDetailsConfigOptions.FULL.value,
    type_=str,
    scriptable=True,
)

_create_option(
    "client.toolbarMode",
    description="""
        Change the visibility of items in the toolbar and options menu
        (top right of the app). The menu and toolbar contain viewer options
        (e.g. print, record screen, theme toggle) and developer options
        (e.g. deploy, rerun, clear cache).

        Allowed values:
        - "auto"      : Show the developer options if the app is accessed through
                        localhost or through Streamlit Community Cloud as a developer.
                        Hide them otherwise.
        - "developer" : Show the developer options.
        - "viewer"    : Hide the developer options, including the rerun, clear
                        cache, and deploy button from the toolbar and menu.
        - "minimal"   : Show only options set externally (e.g. through
                        Streamlit Community Cloud) or through
                        st.set_page_config. If there are no such options,
                        hide the menu. When the menu is shown and there is
                        more than one theme to choose from, it also includes
                        the theme selector.
    """,
    default_val="auto",
    type_=str,
    scriptable=True,
)

_create_option(
    "client.disableDataExport",
    description="""
        When true, hides or disables the built-in controls for exporting
        data from components that support it:

        - Hides the CSV download button for st.dataframe, st.data_editor,
          and chart table views.
        - Disables clipboard copy and cut for st.dataframe, st.data_editor,
          and chart table views. Pasting into st.data_editor stays enabled.
        - Hides chart and diagram image downloads (PNG/SVG), including
          Vega-Lite/Altair, ECharts, Plotly, and Mermaid. Image-download
          controls that the app configures itself, such as an ECharts
          toolbox or a custom Plotly modeBarButtons list, are not affected.
        - Hides copy actions for code blocks (st.code and Markdown), Mermaid
          source, the Vega-Lite spec, st.json (value icons and path copy),
          dataframe column names and JSON cells, and the links shown below
          exception messages (Copy, Ask Google, and Ask ChatGPT).

        st.download_button is not affected; authors already control it with
        disabled=. st.audio_input's "Download as WAV" action is also not
        affected; it saves the viewer's own recording rather than app data.

        This only hides the built-in export and copy controls. It does not
        prevent users from otherwise accessing the underlying data (e.g. via
        screenshots, browser developer tools, network inspection, or the
        agent API), so it should not be relied upon as a security or
        data-protection control.
    """,
    default_val=False,
    type_=bool,
    scriptable=True,
)

_create_option(
    "client.showSidebarNavigation",
    description="""
        Controls whether to display the default sidebar page navigation in a
        multi-page app. This only applies when app's pages are defined by the
        `pages/` directory.
    """,
    default_val=True,
    type_=bool,
    scriptable=True,
)

_create_option(
    "client.showErrorLinks",
    description="""
        Controls whether to show external help links (Google, ChatGPT) in
        error displays. The following values are valid:
        - "auto" (default): Links are shown only on localhost.
        - True: Links are shown on all domains.
        - False: Links are never shown.
    """,
    default_val="auto",
    type_=str,
)

_DEFAULT_ALLOWED_MESSAGE_ORIGINS = [
    # Community-cloud related domains.
    # We can remove these in the future if community cloud
    # provides those domains via the host-config endpoint.
    "https://devel.streamlit.test",
    "https://*.streamlit.apptest",
    "https://*.streamlitapp.test",
    "https://*.streamlitapp.com",
    "https://share.streamlit.io",
    "https://share-demo.streamlit.io",
    "https://share-head.streamlit.io",
    "https://share-staging.streamlit.io",
    "https://*.demo.streamlit.run",
    "https://*.head.streamlit.run",
    "https://*.staging.streamlit.run",
    "https://*.streamlit.run",
    "https://*.demo.streamlit.app",
    "https://*.head.streamlit.app",
    "https://*.staging.streamlit.app",
    "https://*.streamlit.app",
]

_create_option(
    "client.allowedOrigins",
    description="""
        An allow-list of origins from which a deployed Streamlit app can receive
        cross-origin messages via postMessage when embedded in an iframe. These
        messages allow the parent frame to control the app (e.g., stop script,
        rerun script, set auth tokens). If not specified, a default list of
        origins is used for Community Cloud deployments.

        Note: This config option is not tamper-proof since app code can modify
        the configuration. For platforms hosting untrusted app code, it is
        recommended to override the /_stcore/host-config endpoint at the
        platform or proxy level and return the allowed origins from that
        endpoint instead.

        Example: ['https://*.streamlit.app', 'https://*.demo.streamlit.app']
    """,
    visibility="hidden",
    default_val=_DEFAULT_ALLOWED_MESSAGE_ORIGINS,
    multiple=True,
)

# Config Section: Runner #

_create_section("runner", "Settings for how Streamlit executes your script")

_create_option(
    "runner.magicEnabled",
    description="""
        Allows you to type a variable or string by itself in a single line of
        Python code to write it to the app.
    """,
    default_val=True,
    type_=bool,
)

_create_option(
    "runner.postScriptGC",
    description="""
        Run the Python Garbage Collector after each script execution.

        This can help avoid excess memory use in Streamlit apps, but could
        introduce delay in rerunning the app script for high-memory-use
        applications.
    """,
    default_val=True,
    type_=bool,
    visibility="hidden",
)

_create_option(
    "runner.fastReruns",
    description="""
        Handle script rerun requests immediately, rather than waiting for
        script execution to reach a yield point.

        This makes Streamlit much more responsive to user interaction, but it
        can lead to race conditions in apps that mutate session_state data
        outside of explicit session_state assignment statements.
    """,
    default_val=True,
    type_=bool,
)

_create_option(
    "runner.enforceSerializableSessionState",
    description="""
        Raise an exception after adding unserializable data to Session State.

        Some execution environments may require serializing all data in Session
        State, so it may be useful to detect incompatibility during development,
        or when the execution environment will stop supporting it in the future.
    """,
    default_val=False,
    type_=bool,
)

_create_option(
    "runner.enumCoercion",
    description="""
        Adjust how certain 'options' widgets like radio, selectbox, and
        multiselect coerce Enum members.

        This is useful when the Enum class gets re-defined during a script
        re-run. For more information, check out the docs:
        https://docs.streamlit.io/develop/concepts/design/custom-classes#enums

        Allowed values:
        - "off": Disables Enum coercion.
        - "nameOnly": Enum classes can be coerced if their member names match.
        - "nameAndValue": Enum classes can be coerced if their member names AND
          member values match.
    """,
    default_val="nameOnly",
    type_=str,
)

_create_option(
    "runner.parallelMaxWorkers",
    description="""
        Maximum number of parallel fragment worker threads per script run.
        Sizes the per-run thread pool. Defaults to Python's
        ThreadPoolExecutor default (min(32, os.cpu_count() + 4)).
    """,
    default_val=None,
    type_=int,
)

_create_option(
    "runner.cacheBackgroundRefreshMaxWorkers",
    description="""
        Maximum number of concurrent background refreshes for cached functions
        that use refresh_mode="background" (@st.cache_data / @st.cache_resource).
        Sizes a single, process-wide thread pool shared by all such functions;
        when it is saturated, extra refreshes are skipped (the stale value is
        still served) rather than queued.

        Set to 0 to disable background refresh entirely: stale entries are then
        recomputed by a blocking foreground call at the configured hard-expiry
        bound.
    """,
    visibility="hidden",
    default_val=4,
    type_=int,
)

_create_option(
    "runner.cacheBackgroundRefreshTTLMultiplier",
    description="""
        Multiplier applied to a cached function's ttl to set the hard-expiration
        bound for refresh_mode="background". Hard expiry occurs at
        multiplier * ttl. The default is 2.0, so stale values can be served
        for one additional ttl while Streamlit attempts a background refresh.

        This is a process-wide bound for every refresh_mode="background"
        function in the process, not a per-function default. Raising it to
        keep one long-idle cache also keeps stale entries for every other
        background cache for (multiplier - 1) * ttl.

        Values must be finite and greater than 1.0. Invalid values are ignored
        with a warning and the default 2.0 is used. Values of 1.0 would remove
        the stale window; values below 1.0 would hard-expire before the
        freshness ttl. Use refresh_mode="foreground" to never serve stale
        values. Larger values keep entries longer after idle periods or
        refresh failures, at the cost of higher memory use and older served
        data. Applies to both @st.cache_data and @st.cache_resource.
    """,
    default_val=2.0,
    type_=float,
)

_create_option(
    "runner.connectionDefaultTTL",
    description="""
        Default time to live, in seconds, for ``st.connection`` when its
        ``ttl`` argument is omitted entirely.

        ``None`` (default) leaves such connections cached until they are
        cleared. Passing ``ttl`` explicitly to ``st.connection`` -- including
        ``ttl=None`` -- always uses that value and ignores this default.

        This default applies to every connection type, including caller's-rights
        connections and the Snowflake connection in Streamlit in Snowflake.
        Expiry closes the connection, and the next ``st.connection`` call opens
        a new one. Pass an explicit ``ttl`` to override it for one connection.
    """,
    default_val=None,
    type_=float,
)

_create_option(
    "runner.cacheHashSeed",
    description="""
        Escape hatch for an app whose @st.cache_data / @st.cache_resource cache
        returns the wrong value for a large pandas, polars, or numpy object.

        Large objects are hashed from a fixed random sample rather than in full,
        which keeps cache lookups fast. Because the sample positions are derived
        from this seed, two large objects that differ only outside the sampled
        positions produce the same cache key, and the cached value of one is
        returned for the other.

        Set an integer from 0 to 4294967295 (2**32 - 1) to move which positions
        are sampled. This does not eliminate collisions -- it selects a different
        set of them -- so it resolves a collision an app has actually hit rather
        than guaranteeing uniqueness. A value that cannot be converted to an
        integer, or that falls outside that range, is ignored with a warning and
        the default is used instead. A float is truncated toward zero, so 1.5
        becomes 1.

        Changing this value changes the cache key of every large object and so
        invalidates existing cached entries. Keep it stable across restarts and
        across replicas, or a shared/persisted cache will miss.

        If you need hashing to be exact rather than a different sample, pass your
        own function for the type via the ``hash_funcs`` argument of
        @st.cache_data / @st.cache_resource, which bypasses sampling entirely.
    """,
    default_val=0,
    type_=int,
)

# Config Section: Server #

_create_section("server", "Settings for the Streamlit server")


_create_option(
    "server.folderWatchList",
    description="""
        List of directories to watch for changes.

        By default, Streamlit watches files in the current working directory
        and its subdirectories. Use this option to specify additional
        directories to watch. Paths must be absolute.
    """,
    default_val=[],
    multiple=True,
)

_create_option(
    "server.folderWatchBlacklist",
    description="""
        List of directories to ignore for changes.

        By default, Streamlit watches files in the current working directory
        and its subdirectories. Use this option to specify exceptions within
        watched directories. Paths can be absolute or relative to the current
        working directory.

        Example: ['/home/user1/env', 'relative/path/to/folder']
    """,
    default_val=[],
    multiple=True,
)

_create_option(
    "server.fileWatcherType",
    description="""
        Change the type of file watcher used by Streamlit, or turn it off
        completely.

        Allowed values:
        - "auto"     : Streamlit will attempt to use the watchdog module and
                       falls back to polling if watchdog isn't available. In WSL
                       environments, polling is always used for compatibility.
        - "watchdog" : Force Streamlit to use the watchdog module.
        - "poll"     : Force Streamlit to always use polling.
        - "none"     : Streamlit will not watch files.
    """,
    default_val="auto",
    type_=str,
)

_create_option(
    "server.enableExpensiveMemoryStats",
    description="""
        If True, Streamlit will use a recursive object graph traversal to
        calculate memory usage statistics for the /_stcore/metrics endpoint.

        This can be slow for large session state or cached resource objects. If
        False (the default), Streamlit reports fast proxy values for those
        objects: item counts (the number of cached entries or session-state
        keys) rather than byte sizes. The cache_memory_bytes metric will
        therefore reflect entry counts, not memory consumption, for those
        objects.
    """,
    default_val=False,
    type_=bool,
)

_create_option(
    "server.maxCacheDataSize",
    description="""
        Maximum combined serialized size of all in-memory @st.cache_data entries
        across functions and sessions. This limit counts serialized bytes, not
        process RSS, and does not apply to st.cache_resource.
        Use a binary-unit string such as "2gb" or "500mb" (units are powers of
        1024). Leave unset (the default), or set to bare TOML 0 or the string
        "0", to disable the limit.
        When the total exceeds the limit, Streamlit evicts the least-recently-used
        in-memory entries; persisted disk entries are not deleted. A single value
        larger than the limit is still cached. Budget enforcement runs when entries
        are inserted and can reduce throughput when many sessions populate caches
        concurrently. Streamlit reads this value when the server starts.
    """,
    default_val=None,
    type_=str,
)


@_create_option("server.cookieSecret", type_=str, sensitive=True)
@util.memoize
def _server_cookie_secret() -> str:
    """Symmetric key used to produce signed cookies. If deploying on multiple
    replicas, this should be set to the same value across all replicas to ensure
    they all share the same secret.

    Default: randomly generated secret key.
    """
    return secrets.token_hex()


@_create_option("server.headless", type_=bool)
def _server_headless() -> bool:
    """If false, will attempt to open a browser window on start.

    Default: false unless (1) we are on a Linux box where DISPLAY is unset, or
    (2) we are running in the Streamlit Atom plugin.
    """
    # Check if we are running in Linux and DISPLAY is unset
    return (
        env_util.IS_LINUX_OR_BSD
        and not os.getenv("DISPLAY")
        and not os.getenv("WAYLAND_DISPLAY")
    )


_create_option(
    "server.showEmailPrompt",
    description="""
        Whether to show a terminal prompt for the user's email address when
        they run Streamlit (locally) for the first time. If you set
        `server.headless=True`, Streamlit will not show this prompt.
    """,
    default_val=True,
    type_=bool,
)

_create_option(
    "server.runOnSave",
    description="""
        Automatically rerun script when the file is modified on disk.
    """,
    default_val=False,
    type_=bool,
)

_create_option(
    "server.allowRunOnSave",
    description="""
        Allows users to automatically rerun when app is updated.
    """,
    visibility="hidden",
    default_val=True,
    type_=bool,
)


@_create_option("server.address")
def _server_address() -> str | None:
    """The address where the server will listen for client and browser
    connections.

    Use this if you want to bind the server to a specific address.
    If set to a specific IP address, the server will only be accessible from
    that address, and not from any aliases (like localhost).

    When left unset (the default), Streamlit listens on all interfaces by
    binding to the IPv6 dual-stack wildcard ("::"), serving both IPv6 and
    IPv4 clients and falling back to "0.0.0.0" when dual-stack binding is
    unavailable. Setting "0.0.0.0" explicitly binds IPv4 interfaces only, so
    IPv6 clients (including browsers that resolve localhost to ::1) can't
    connect.

    Default: (unset)
    """
    return None


_create_option(
    "server.port",
    description="""
        The port where the server will listen for browser connections.
    """,
    default_val=8501,
    type_=int,
)

_create_option(
    "server.scriptHealthCheckEnabled",
    visibility="hidden",
    description="""
        Flag for enabling the script health check endpoint. It's used for checking if
        a script loads successfully. On success, the endpoint will return a 200
        HTTP status code. On failure, the endpoint will return a 503 HTTP status code.

        Note: This is an experimental Streamlit internal API. The API is subject
        to change anytime so this should be used at your own risk
    """,
    default_val=False,
    type_=bool,
)

_create_option(
    "server.baseUrlPath",
    description="""
        The base path for the URL where Streamlit should be served from.
    """,
    default_val="",
    type_=str,
)

_create_option(
    "server.customComponentBaseUrlPath",
    description="""
        The base path for the URL where Streamlit should serve custom
        components. If this config var is set and a call to ``declare_component``
        does not specify a URL, the component's URL will be set to
        ``f"{server.customComponentBaseUrlPath}/{component_name}/"``.
    """,
    default_val="",
    type_=str,
    visibility="hidden",
)

# TODO: Rename to server.enableCorsProtection.
_create_option(
    "server.enableCORS",
    description="""
        Enables support for Cross-Origin Resource Sharing (CORS) protection,
        for added security.

        If you set this option to `False`, Streamlit sends
        `Access-Control-Allow-Origin: *` on most HTTP routes and accepts a
        WebSocket connection from any origin. Streamlit does not enable this
        option for you when `server.enableXsrfProtection` is `True`.
    """,
    default_val=True,
    type_=bool,
)

_create_option(
    "server.corsAllowedOrigins",
    description="""
        Allowed list of origins.

        If CORS protection is enabled (`server.enableCORS=True`), use this
        option to set a list of allowed origins that the Streamlit server will
        accept traffic from.

        This config option does nothing if CORS protection is disabled.

        Example: ['http://example.com', 'https://streamlit.io']
    """,
    default_val=[],
    multiple=True,
)

_create_option(
    "server.allowedHosts",
    description="""
        Allow-list of hostnames for incoming WebSocket connections.

        Use this option to protect against DNS rebinding attacks when the
        hostnames used to access the app are known. Ports in the Host header are
        ignored. Wildcard subdomains are supported with a leading `*.`. Use `*`
        to accept any valid Host header.

        If this list is empty (the default), Streamlit accepts any Host header
        to preserve compatibility with dynamically configured reverse proxies
        and custom domains.

        Example: ['localhost', 'app.example.com', '*.example.com']
    """,
    default_val=[],
    multiple=True,
)

_create_option(
    "server.enableXsrfProtection",
    description="""
        Enables support for Cross-Site Request Forgery (XSRF) protection, for
        added security.

        This option does not enable `server.enableCORS`. Streamlit does not
        need a valid XSRF token to open a WebSocket connection, so this option
        does not replace `server.enableCORS`.
    """,
    default_val=True,
    type_=bool,
)

_create_option(
    "server.xsrfCookieSameSite",
    description="""
        Controls the SameSite attribute of the cookie Streamlit uses for
        Cross-Site Request Forgery (XSRF) protection. This only has an effect
        when XSRF protection is enabled (via ``server.enableXsrfProtection`` or
        an ``[auth]`` section in your secrets); otherwise no XSRF cookie is set.
        It does not affect authentication cookies, which always use
        SameSite=Lax.

        Allowed values:
        - "lax" (default): The XSRF cookie is sent on same-site requests and
          top-level cross-site navigations. This is the recommended, secure
          default.
        - "strict": The XSRF cookie is only sent on same-site requests.
        - "none": The XSRF cookie is sent on all requests, including cross-site
          requests. This is required when embedding a Streamlit app in an
          iframe hosted on a different origin (for example, to make
          ``st.file_uploader`` work inside a cross-origin iframe). Browsers
          only accept ``SameSite=None`` cookies that also have the ``Secure``
          attribute, so Streamlit sets ``Secure`` automatically in this case.
          This means your app must be served over HTTPS (either directly or via
          a TLS-terminating proxy), otherwise browsers will drop the cookie.

        Note: Setting this to "none" relaxes the browser's SameSite-based CSRF
        mitigation, so protection then relies on Streamlit's XSRF token
        validation together with the CORS origin allowlist. Only use "none" if
        you understand this tradeoff.
    """,
    default_val="lax",
    type_=str,
)

_create_option(
    "server.xsrfCookiePartitioned",
    description="""
        Whether to add the ``Partitioned`` attribute to the cookie Streamlit
        uses for Cross-Site Request Forgery (XSRF) protection. Enable this when
        your app is embedded in an iframe on a different site and
        ``st.file_uploader`` fails because the browser blocks third-party
        cookies.

        The attribute opts the cookie into partitioned storage (CHIPS, Cookies
        Having Independent Partitioned State), so the browser keeps a separate
        copy of the cookie for each top-level site that embeds your app. This
        only has an effect when XSRF protection is enabled (via
        ``server.enableXsrfProtection`` or an ``[auth]`` section in your
        secrets). It does not affect authentication cookies.

        This option requires ``server.xsrfCookieSameSite`` to be "none",
        because the browser never sends a Lax or Strict cookie in a cross-site
        context. Browsers also require partitioned cookies to be ``Secure``,
        so Streamlit sets ``Secure`` automatically and your app must be served
        over HTTPS (either directly or via a TLS-terminating proxy).

        Notes:
        - Browsers store a partitioned cookie separately from an existing
          unpartitioned cookie with the same name. A browser that still holds
          the old cookie may send both until its session ends. Both normally
          carry the same token, but in rare cases requests can be rejected.
        - Safari 18.5 through 26.1 (including iOS) do not support
          ``Partitioned`` cookies, and Safari 18.5 is reported to reject
          cookies that carry the attribute, so uploads can fail in those
          versions while this option is on. Support returns in Safari 26.2.
          Leave this option off if you need to support those versions.
    """,
    default_val=False,
    type_=bool,
)

_create_option(
    "server.maxUploadSize",
    description="""
        Max size, in megabytes, for files uploaded with the file_uploader.
    """,
    # If this default is changed, please also update the docstring
    # for `DeltaGenerator.file_uploader`.
    default_val=200,
    type_=int,
)

_create_option(
    "server.maxMessageSize",
    description="""
        Max size, in megabytes, of messages that can be sent via the WebSocket
        connection.
    """,
    default_val=200,
    type_=int,
)

_create_option(
    "server.maxWidgetStateSize",
    description="""
        Max size, in megabytes, of client-sent WebSocket messages and aggregate
        widget state accepted for a single script rerun.
    """,
    visibility="hidden",
    default_val=25,
    type_=int,
)

_create_option(
    "server.enableWebsocketCompression",
    description="""
        Enables support for websocket compression.
    """,
    default_val=False,
    type_=bool,
)

_create_option(
    "server.websocketPingInterval",
    description="""
        The interval (in seconds) at which the server pings the client to keep
        the websocket connection alive.

        If this is not set, the server pings every 30 seconds. The pings keep
        proxies and load balancers from closing an idle connection, so the
        interval must be shorter than their idle timeouts. Pings don't extend
        a limit on the total duration of a request or connection.

        This option applies to Streamlit's built-in server. An `st.App` served
        by another ASGI server, such as `uvicorn`, uses that server's ping
        setting.

        The default value should work for most deployments. However, if you're
        experiencing frequent disconnections in certain proxy setups (e.g.,
        "Connection error" messages), you may want to try adjusting this value.

        Note: When you set this option, Streamlit automatically sets the ping
        timeout to match this interval.
    """,
    default_val=None,
    type_=int,
)

_create_option(
    "server.enableStaticServing",
    description="""
        Enable serving files from a `static` directory in the running app's
        directory.
    """,
    default_val=False,
    type_=bool,
)

_create_option(
    "server.disconnectedSessionTTL",
    description="""
        TTL in seconds for sessions whose websockets have been disconnected.

        A browser that reconnects within this time keeps its session state,
        uploaded files, and session-scoped caches. The server asks a script run
        that was in progress when the connection closed to stop, which takes
        effect at its next Streamlit command, and the script reruns after the
        browser reconnects.

        Once this time has passed, the server shuts the session down and
        releases its session state, uploaded files, and session-scoped caches.
        The server keeps at most 128 disconnected sessions. When it's full, it
        shuts down the least recently used one before its time is up.

        If you are using load balancing or replication in your deployment, you
        must enable session stickiness in your proxy to guarantee reconnection
        to the existing session. For more information, see
        https://docs.streamlit.io/replication.
    """,
    default_val=120,
    type_=int,
)

_create_option(
    "server.enableAgentApi",
    description="""
        Enable the agent API, which lets a non-browser client drive the app
        over HTTP at `/_stcore/agent/interact`, or as a remote MCP server at
        `/_stcore/agent/mcp`. `/_stcore/agent/openapi.json` describes the
        protocol, and reports whether the API is on.

        The API is off by default. Once on, it is served wherever the app is,
        with the same Host allow-list as the app's WebSocket, and a caller gets
        no more access than the app gives a browser. Requests from web pages
        are refused unless their origin is in `server.corsAllowedOrigins`.
        Identity comes from `server.trustedUserHeaders`; without it, agent
        sessions are anonymous. A proxy that strips client-supplied identity
        headers must also strip them from requests to `/_stcore/agent/`, not
        only from the WebSocket.

        Note: This is an experimental feature. The API and its options are
        subject to change.
    """,
    default_val=False,
    type_=bool,
)

_create_option(
    "server.agentWaitTimeout",
    description="""
        Maximum number of seconds an agent API request waits for the app to
        finish running, including any reruns it triggers, before returning
        `wait_timed_out`.

        This bounds the wait, not the run: the app keeps running. To keep
        waiting, send only the `session_id` from the `wait_timed_out`
        response; that request waits for the same run instead of starting
        another. Resending a request without a `session_id` starts a new
        session and runs the app again. Keep this below the request timeout
        of the clients you expect.

        Note: This is part of the experimental agent API. See
        `server.enableAgentApi`.
    """,
    default_val=30,
    type_=int,
)

_create_option(
    "server.agentSessionTTL",
    description="""
        TTL in seconds for idle agent API sessions.

        Streamlit closes an agent session after it has been idle this long, so
        clients do not have to close sessions. A later request with that
        session's ID gets `unknown_session`.

        Note: This is part of the experimental agent API. See
        `server.enableAgentApi`.
    """,
    default_val=900,
    type_=int,
)

_create_option(
    "server.agentMaxSessions",
    description="""
        Maximum number of agent API sessions the server holds at once.

        Each session stays in memory after the request that created it, so
        this limit caps the memory a client can use by creating sessions
        repeatedly. At the limit, Streamlit first closes sessions idle longer
        than `server.agentSessionTTL`, then refuses new ones with
        `too_many_sessions`.

        Note: This is part of the experimental agent API. See
        `server.enableAgentApi`.
    """,
    default_val=100,
    type_=int,
)

_create_option(
    "server.agentPreviewRows",
    description="""
        Maximum number of rows an agent API response includes inline in the
        `data.preview` of a table or chart: `st.dataframe`, `st.data_editor`,
        `st.table`, and Vega-Lite charts (`st.altair_chart`,
        `st.vega_lite_chart`, and built-in charts such as `st.line_chart`).

        For an element with more rows, the response reports
        `data.complete: false` and serves the full data at `data.url`, unless
        `data.unavailable` says why it cannot.

        Note: This is part of the experimental agent API. See
        `server.enableAgentApi`.
    """,
    default_val=100,
    type_=int,
)

_create_option(
    "server.enableAgentMcpApps",
    description="""
        Let the MCP endpoint at `/_stcore/agent/mcp` show the app to the user
        inside chat applications that support MCP Apps.

        When this is on, the endpoint also lists the `show_view` tool, which
        the model calls to show the app as it is in an agent session, and
        serves the view that tool renders. The view is read-only and shows the
        app as it was when the model showed it. Everything the view exchanges
        with the app travels as MCP tool calls, so it needs no address or
        credentials beyond the MCP connection. It requires
        `server.enableAgentApi`.

        Note: This is an experimental feature, part of the experimental agent
        API. See `server.enableAgentApi`. It and its options are subject to
        change.
    """,
    default_val=False,
    type_=bool,
)

_create_option(
    "server.agentViewAssetsUrl",
    description="""
        The URL of the folder that the view of `server.enableAgentMcpApps` loads
        the app's frontend from. Leave it empty to load it from the folder of
        this Streamlit release on the CDN that hosts the static files.

        The view runs in a sandbox of the chat application, which allows it to
        load files from this URL's origin only. The folder must serve the
        frontend's main files under fixed names, `static/js/index.js` and
        `static/css/index.css`, and allow cross-origin requests. Set it to
        use a frontend that is not on the CDN, such as a development build.

        The URL must be an absolute `https` URL, or an `http` URL whose host is
        `localhost`, `127.0.0.1` or `[::1]`, and must have no credentials,
        query string or fragment. A chat application served over `https`
        blocks files from any other `http` origin.
    """,
    default_val="",
    type_=str,
)

_create_option(
    "server.trustedUserHeaders",
    description="""
        HTTP headers to embed in st.user.

        Configures HTTP headers whose values, on websocket connect, will be saved in
        st.user. Each key is the header name to map, and each value is the key in
        st.user to save the value under. If the configured header occurs multiple times
        in the request, the first value will be used. Multiple headers may not point to
        the same user key, and an error will be thrown on initialization if this is
        done.

        Streamlit also maps these headers into st.user for agent API sessions,
        on both `/_stcore/agent/interact` (HTTP) and `/_stcore/agent/mcp`
        (MCP). See `server.enableAgentApi`.

        Warning: Streamlit trusts these header values as they arrive. Run
        Streamlit behind a proxy that sets the configured headers and strips
        copies the client sent, on WebSocket connections and on requests to
        `/_stcore/agent/`. A client that can send the headers itself, for
        example by reaching Streamlit directly, can claim any identity.

        If configured using an environment variable or CLI option, it should be a
        single JSON-formatted dict of string-to-string.

        Example: trustedUserHeaders = { "X-Forwarded-Email" = "email" } in
        config.toml (or {"X-Forwarded-Email": "email"} as JSON) maps the
        X-Forwarded-Email header to st.user.email.

        Note: This is an experimental API subject to change.
    """,
    default_val={},
    # This is used by click. We accept a JSON string, so this is a str.
    type_=str,
)

_create_option(
    "server.unsafeMetricsUserAttributes",
    description="""
        Attributes from st.user to expose as labels on per-user analytics metrics
        published at the /_stcore/metrics endpoint.

        Each entry is a key in st.user (typically populated via
        server.trustedUserHeaders). When this list is non-empty, Streamlit emits a
        ``user_session_events`` metric family labeled with these attributes, enabling
        per-user app analytics (opens, unique visitors) for host platforms that scrape
        the metrics endpoint.

        When empty (default), no per-user metrics are emitted and the metrics endpoint
        output is unchanged.

        Warning: configured attribute values (e.g. email) are exposed in plaintext on
        the unauthenticated metrics endpoint and retained in process memory for each
        distinct label set seen by the process. Only enable this in trusted,
        access-controlled environments. The ``unsafe`` prefix is intentional.

        Example: ['email', 'user_name']
    """,
    default_val=[],
    multiple=True,
    visibility="hidden",
)

# Config Section: Browser #

_create_section("browser", "Configuration of non-UI browser options.")


_create_option(
    "browser.serverAddress",
    description="""
        Internet address where users should point their browsers in order to
        connect to the app. Can be IP address or DNS name and path.

        This is used to:
        - Set the correct URL for CORS and XSRF protection purposes.
        - Show the URL on the terminal
        - Open the browser
    """,
    default_val="localhost",
    type_=str,
)


_create_option(
    "browser.gatherUsageStats",
    description="""
        Whether to send usage statistics to Streamlit.
    """,
    default_val=True,
    type_=bool,
)


@_create_option("browser.serverPort", type_=int)
def _browser_server_port() -> int:
    """Port where users should point their browsers in order to connect to the
    app.

    This is used to:
    - Set the correct URL for XSRF protection purposes.
    - Show the URL on the terminal (part of `streamlit run`).
    - Open the browser automatically (part of `streamlit run`).

    This option is for advanced use cases. To change the port of your app, use
    `server.Port` instead.

    Default: whatever value is set in server.port.
    """
    return int(get_option("server.port"))


_SSL_PRODUCTION_WARNING = [
    (
        "DO NOT USE THIS OPTION IN A PRODUCTION ENVIRONMENT. It has not gone through "
        "security audits or performance tests. For a production environment, we "
        "recommend performing SSL termination through a load balancer or reverse proxy."
    )
]

_create_option(
    "server.sslCertFile",
    description=(
        f"""
        Server certificate file for connecting via HTTPS.
        Must be set at the same time as "server.sslKeyFile".

        {_SSL_PRODUCTION_WARNING}
        """
    ),
)

_create_option(
    "server.sslKeyFile",
    description=(
        f"""
        Cryptographic key file for connecting via HTTPS.
        Must be set at the same time as "server.sslCertFile".

        {_SSL_PRODUCTION_WARNING}
        """
    ),
)

# Config Section: UI #

_create_section("ui", "Configuration of UI elements displayed in the browser.")

_create_option(
    "ui.hideTopBar",
    description="""
        Flag to hide most of the UI elements found at the top of a Streamlit app.

        NOTE: This does *not* hide the main menu in the top-right of an app.
    """,
    default_val=False,
    type_=bool,
    visibility="hidden",
)


# Config Section: Magic #

_create_section("magic", "Settings for how Streamlit pre-processes your script")

_create_option(
    "magic.displayRootDocString",
    description="""
        Streamlit's "magic" parser typically skips strings that appear to be
        docstrings. When this flag is set to True, Streamlit will instead display
        the root-level docstring in the app, just like any other magic string.
        This is useful for things like notebooks.
    """,
    visibility="hidden",
    default_val=False,
    type_=bool,
)

_create_option(
    "magic.displayLastExprIfNoSemicolon",
    description="""
        Make Streamlit's "magic" parser always display the last expression in the
        root file if it has no semicolon at the end. This matches the behavior of
        Jupyter notebooks, for example.
    """,
    visibility="hidden",
    default_val=False,
    type_=bool,
)


# Config Section: Custom Theme #

_create_section("theme", "Settings to define a custom theme for your Streamlit app.")

# Create a section for each custom theme element
for cat in list(CustomThemeCategories):
    if cat == CustomThemeCategories.SIDEBAR:
        _create_section(
            f"theme.{cat.value}",
            f"Settings to define a custom {cat.value} theme in your Streamlit app.",
        )
    elif cat == CustomThemeCategories.LIGHT:
        _create_section(
            f"theme.{cat.value}",
            "Settings to define custom light theme properties that extend the defined [theme] properties.",
        )
    elif cat == CustomThemeCategories.DARK:
        _create_section(
            f"theme.{cat.value}",
            "Settings to define custom dark theme properties that extend the defined [theme] properties.",
        )

    # Create nested sidebar sections
    elif cat == CustomThemeCategories.LIGHT_SIDEBAR:
        _create_section(
            f"theme.{cat.value}",
            """Settings to define custom light theme properties for the sidebar that extend the defined
            [theme.sidebar] properties.""",
        )
    elif cat == CustomThemeCategories.DARK_SIDEBAR:
        _create_section(
            f"theme.{cat.value}",
            """Settings to define custom dark theme properties for the sidebar that extend the defined
            [theme.sidebar] properties.""",
        )

_create_theme_options(
    "base",
    categories=["theme"],
    description="""
        The theme that your custom theme inherits from.

        This can be one of the following:
        - "light": Streamlit's default light theme.
        - "dark": Streamlit's default dark theme.
        - A local file path to a TOML theme file: A local custom theme, like
          "themes/custom.toml".
        - A URL to a TOML theme file: An externally hosted custom theme, like
          "https://example.com/theme.toml".

        A TOML theme file must contain a [theme] table with theme options.
        Any theme options defined in the app's config.toml file will override
        those defined in the TOML theme file.
    """,
)

_create_theme_options(
    "primaryColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Primary accent color.

        Defaults to #c53948 for the light theme and #cf4250 for the dark theme.
    """,
)

_create_theme_options(
    "backgroundColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Background color of the app.

        Defaults to #ffffff for the light theme and #171614 for the dark theme.
        When a sidebar section doesn't set this, the sidebar uses #f8f8f7
        (light) or #21201d (dark) if backgroundColor and
        secondaryBackgroundColor both still match their defaults. Otherwise,
        the sidebar uses the app's secondaryBackgroundColor.
    """,
)

_create_theme_options(
    "secondaryBackgroundColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Background color used for most interactive widgets.

        Defaults to #f8f8f7 for the light theme and #2d2b27 for the dark theme.
        When a sidebar section doesn't set this, the sidebar uses #f1f0ee
        (light) or #2d2b27 (dark) if backgroundColor and
        secondaryBackgroundColor both still match their defaults. Otherwise,
        the sidebar uses the app's backgroundColor.
    """,
)

_create_theme_options(
    "textColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Color used for almost all text.

        Defaults to #2f2d2b for the light theme and #edebe8 for the dark theme.
    """,
)

_create_theme_options(
    "redColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Red color used in the basic color palette. Charts with the default
        Streamlit theme also use it for falling candlesticks in
        `st.echarts_chart` and `st.plotly_chart` and for decreasing steps in
        Plotly waterfall charts.

        By default, this is #d94a57 for the light theme and #f2919a for the
        dark theme.

        Setting `redColor` without `redBackgroundColor` replaces the opaque
        `redBackgroundColor` default with a translucent color Streamlit derives
        from `redColor` (10% opacity in light themes, 20% in dark), even when
        `redColor` equals its documented default.
    """,
)

_create_theme_options(
    "orangeColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Orange color used in the basic color palette.

        By default, this is #e0682b for the light theme and #f2a56d for the
        dark theme.

        Setting `orangeColor` without `orangeBackgroundColor` replaces the opaque
        `orangeBackgroundColor` default with a translucent color Streamlit derives
        from `orangeColor` (10% opacity in light themes, 20% in dark), even when
        `orangeColor` equals its documented default.
    """,
)

_create_theme_options(
    "yellowColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Yellow color used in the basic color palette.

        By default, this is #bb8300 for the light theme and #fbd54f for the
        dark theme.

        Setting `yellowColor` without `yellowBackgroundColor` replaces the opaque
        `yellowBackgroundColor` default with a translucent color Streamlit derives
        from `yellowColor` (10% opacity in light themes, 20% in dark), even when
        `yellowColor` equals its documented default.
    """,
)

_create_theme_options(
    "blueColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Blue color used in the basic color palette.

        By default, this is #3b82f6 for the light theme and #85b8f8 for the
        dark theme.

        Setting `blueColor` without `blueBackgroundColor` replaces the opaque
        `blueBackgroundColor` default with a translucent color Streamlit derives
        from `blueColor` (10% opacity in light themes, 20% in dark), even when
        `blueColor` equals its documented default.
    """,
)

_create_theme_options(
    "greenColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Green color used in the basic color palette. Charts with the default
        Streamlit theme also use it for rising candlesticks in
        `st.echarts_chart` and `st.plotly_chart` and for increasing steps in
        Plotly waterfall charts.

        By default, this is #079464 for the light theme and #7ed5b0 for the
        dark theme.

        Setting `greenColor` without `greenBackgroundColor` replaces the opaque
        `greenBackgroundColor` default with a translucent color Streamlit derives
        from `greenColor` (10% opacity in light themes, 20% in dark), even when
        `greenColor` equals its documented default.
    """,
)

_create_theme_options(
    "violetColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Violet color used in the basic color palette.

        By default, this is #9b5de5 for the light theme and #bf8ef7 for the
        dark theme.

        Setting `violetColor` without `violetBackgroundColor` replaces the opaque
        `violetBackgroundColor` default with a translucent color Streamlit derives
        from `violetColor` (10% opacity in light themes, 20% in dark), even when
        `violetColor` equals its documented default.
    """,
)

_create_theme_options(
    "grayColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Gray color used in the basic color palette.

        By default, this is #6b7280 for the light theme and #a9a5a0 for the
        dark theme.

        Setting `grayColor` without `grayBackgroundColor` replaces the opaque
        `grayBackgroundColor` default with a translucent color Streamlit derives
        from `grayColor` (10% opacity in light themes, 20% in dark), even when
        `grayColor` equals its documented default.
    """,
)

_create_theme_options(
    "redBackgroundColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Red background color used in the basic color palette.

        When unset, this is #fff1f2 for the light theme and #412023 for the dark
        theme (opaque defaults).

        If `redColor` is set and this option is unset, Streamlit derives a
        translucent background from `redColor` (10% opacity in light
        themes, 20% in dark) instead — even when `redColor` equals its
        documented default.
    """,
)

_create_theme_options(
    "orangeBackgroundColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Orange background color used for the basic color palette.

        When unset, this is #fff6ed for the light theme and #342414 for the dark
        theme (opaque defaults).

        If `orangeColor` is set and this option is unset, Streamlit derives a
        translucent background from `orangeColor` (10% opacity in light
        themes, 20% in dark) instead — even when `orangeColor` equals its
        documented default.
    """,
)

_create_theme_options(
    "yellowBackgroundColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Yellow background color used for the basic color palette.

        When unset, this is #fffae5 for the light theme and #302917 for the dark
        theme (opaque defaults).

        If `yellowColor` is set and this option is unset, Streamlit derives a
        translucent background from `yellowColor` (10% opacity in light
        themes, 20% in dark) instead — even when `yellowColor` equals its
        documented default.
    """,
)

_create_theme_options(
    "blueBackgroundColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Blue background color used for the basic color palette.

        When unset, this is #edf5ff for the light theme and #1e2a3d for the dark
        theme (opaque defaults).

        If `blueColor` is set and this option is unset, Streamlit derives a
        translucent background from `blueColor` (10% opacity in light
        themes, 20% in dark) instead — even when `blueColor` equals its
        documented default.
    """,
)

_create_theme_options(
    "greenBackgroundColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Green background color used for the basic color palette.

        When unset, this is #f1fbf6 for the light theme and #0e2f24 for the dark
        theme (opaque defaults).

        If `greenColor` is set and this option is unset, Streamlit derives a
        translucent background from `greenColor` (10% opacity in light
        themes, 20% in dark) instead — even when `greenColor` equals its
        documented default.
    """,
)

_create_theme_options(
    "violetBackgroundColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Violet background color used for the basic color palette.

        When unset, this is #f8f2ff for the light theme and #332244 for the dark
        theme (opaque defaults).

        If `violetColor` is set and this option is unset, Streamlit derives a
        translucent background from `violetColor` (10% opacity in light
        themes, 20% in dark) instead — even when `violetColor` equals its
        documented default.
    """,
)

_create_theme_options(
    "grayBackgroundColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Gray background color used for the basic color palette.

        When unset, this is #f5f4f2 for the light theme and #2c2925 for the dark
        theme (opaque defaults).

        If `grayColor` is set and this option is unset, Streamlit derives a
        translucent background from `grayColor` (10% opacity in light
        themes, 20% in dark) instead — even when `grayColor` equals its
        documented default.
    """,
)

_create_theme_options(
    "redTextColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Red text color used for the basic color palette.

        Defaults to #9e303b for the light theme and #f2919a for the dark
        theme.

        If `redColor` is set and this option is unset, Streamlit derives the
        text color from `redColor` (darkened by 15% in light themes,
        lightened by 15% in dark) instead — even when `redColor` equals
        its documented default.
    """,
)

_create_theme_options(
    "orangeTextColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Orange text color used for the basic color palette.

        Defaults to #9b4519 for the light theme and #f2a56d for the dark
        theme.

        If `orangeColor` is set and this option is unset, Streamlit derives the
        text color from `orangeColor` (darkened by 15% in light themes,
        lightened by 15% in dark) instead — even when `orangeColor` equals
        its documented default.
    """,
)

_create_theme_options(
    "yellowTextColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Yellow text color used for the basic color palette.

        Defaults to #956b0f for the light theme and #fbd54f for the dark
        theme.

        If `yellowColor` is set and this option is unset, Streamlit derives the
        text color from `yellowColor` (darkened by 15% in light themes,
        lightened by 15% in dark) instead — even when `yellowColor` equals
        its documented default.
    """,
)

_create_theme_options(
    "blueTextColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Blue text color used for the basic color palette.

        Defaults to #244fb4 for the light theme and #85b8f8 for the dark
        theme.

        If `blueColor` is set and this option is unset, Streamlit derives the
        text color from `blueColor` (darkened by 15% in light themes,
        lightened by 15% in dark) instead — even when `blueColor` equals
        its documented default.
    """,
)

_create_theme_options(
    "greenTextColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Green text color used for the basic color palette.

        Defaults to #0c5a44 for the light theme and #7ed5b0 for the dark
        theme.

        If `greenColor` is set and this option is unset, Streamlit derives the
        text color from `greenColor` (darkened by 15% in light themes,
        lightened by 15% in dark) instead — even when `greenColor` equals
        its documented default.
    """,
)

_create_theme_options(
    "violetTextColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Violet text color used for the basic color palette.

        Defaults to #6f33b8 for the light theme and #bf8ef7 for the dark
        theme.

        If `violetColor` is set and this option is unset, Streamlit derives the
        text color from `violetColor` (darkened by 15% in light themes,
        lightened by 15% in dark) instead — even when `violetColor` equals
        its documented default.
    """,
)

_create_theme_options(
    "grayTextColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Gray text color used for the basic color palette.

        Defaults to #686255 for the light theme and #b8b3a8 for the dark
        theme.

        If `grayColor` is set and this option is unset, Streamlit derives the
        text color from `grayColor` (darkened by 15% in light themes,
        lightened by 15% in dark) instead — even when `grayColor` equals
        its documented default.
    """,
)

_create_theme_options(
    "linkColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Color used for all links.

        This defaults to the resolved value of `blueTextColor`.
    """,
)

_create_theme_options(
    "linkUnderline",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Whether or not links should be displayed with an underline.
    """,
    type_=bool,
)

_create_theme_options(
    "codeTextColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Text color used for code blocks.

        If this isn't set, Streamlit uses the resolved body text color. If
        `backgroundColor`, `secondaryBackgroundColor`, or `primaryColor`
        differs from the base theme, Streamlit uses the resolved
        `greenTextColor` instead.
    """,
)

_create_theme_options(
    "codeBackgroundColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Background color used for code blocks.

        If this isn't set, Streamlit uses the theme's default code
        background. If `backgroundColor`, `secondaryBackgroundColor`, or
        `primaryColor` differs from the base theme, Streamlit derives the
        fill from those colors.
    """,
)

_create_theme_options(
    "font",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The font family for all text, except code blocks.

        This can be one of the following:
        - "sans-serif"
        - "serif"
        - "monospace"
        - The `family` value for a custom font table under [[theme.fontFaces]]
        - A URL to a CSS file in the format of "<font name>:<url>" (like
          "Nunito:https://fonts.googleapis.com/css2?family=Nunito&display=swap")
        - A comma-separated list of these (as a single string) to specify
          fallbacks

        For example, you can use the following:

            font = "cool-font, fallback-cool-font, sans-serif"
    """,
)

_create_theme_options(
    "fontFaces",
    categories=["theme"],
    description="""
        An array of fonts to use in your app.

        Each font in the array is a table (dictionary) that can have the
        following attributes, closely resembling CSS font-face definitions:
        - family
        - url
        - weight (optional)
        - style (optional)
        - unicodeRange (optional)

        To host a font with your app, enable static file serving with
        `server.enableStaticServing=true`.

        You can define multiple [[theme.fontFaces]] tables, including multiple
        tables with the same family if your font is defined by multiple files.

        For example, a font hosted with your app may have a [[theme.fontFaces]]
        table as follows:

            [[theme.fontFaces]]
            family = "font_name"
            url = "app/static/font_file.woff"
            weight = "400"
            style = "normal"
    """,
)

_create_theme_options(
    "baseFontSize",
    categories=["theme"],
    description="""
        The root font size (in pixels) for the app.

        This determines the overall scale of text and UI elements. This is a
        positive integer.

        If this isn't set, the font size will be 16px.
    """,
    type_=int,
)

_create_theme_options(
    "baseFontWeight",
    categories=["theme"],
    description="""
        The root font weight for the app.

        This determines the overall weight of text and UI elements. This is an
        integer multiple of 50. Values can be between 100 and 600, inclusive.

        Streamlit derives heavier weights from this base (+100 / +200 / +300).
        The maximum is 600 so the heaviest derived weight never exceeds 900.

        If this isn't set, the font weight will be set to 400 (normal weight).
    """,
    type_=int,
)

_create_theme_options(
    "metricValueFontSize",
    categories=["theme"],
    description="""
        The font size for st.metric value text.

        Font sizes can be specified in pixels or rem, like "48px" or "3rem".
        If a numeric string is provided without a unit, it will be treated as
        pixels. If you pass an integer or float directly, it will be ignored.

        If this isn't set, the font size will be 2.25rem.
    """,
    type_=str,
)

_create_theme_options(
    "metricValueFontWeight",
    categories=["theme"],
    description="""
        The font weight for st.metric value text.

        This is an integer multiple of 50. Values can be between 100 and 900,
        inclusive.

        If this isn't set, the font weight will inherit from the parent element.
    """,
    type_=int,
)

_create_theme_options(
    "headingFont",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The font family to use for headings.

        This can be one of the following:
        - "sans-serif"
        - "serif"
        - "monospace"
        - The `family` value for a custom font table under [[theme.fontFaces]]
        - A URL to a CSS file in the format of "<font name>:<url>" (like
          "Nunito:https://fonts.googleapis.com/css2?family=Nunito&display=swap")
        - A comma-separated list of these (as a single string) to specify
          fallbacks

        If this isn't set, Streamlit uses `theme.font` for headings.
    """,
)

_create_theme_options(
    "headingFontSizes",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        One or more font sizes for h1-h6 headings.

        If no sizes are set, Streamlit will use the default sizes for h1-h6
        headings. Heading font sizes set in [theme] are not inherited by
        [theme.sidebar]. The following sizes are used by default:
        [
            "2.75rem", # h1 (1.5rem for sidebar)
            "2.25rem", # h2 (1.25rem for sidebar)
            "1.75rem", # h3 (1.125rem for sidebar)
            "1.5rem",  # h4 (1rem for sidebar)
            "1.25rem", # h5 (0.875rem for sidebar)
            "1rem",    # h6 (0.75rem for sidebar)
        ]

        If you specify an array with fewer than six sizes, the unspecified
        heading sizes will be the default values. For example, you can use the
        following array to set the font sizes for h1-h3 headings while keeping
        h4-h6 headings at their default sizes:
            headingFontSizes = ["3rem", "2.875rem", "2.75rem"]

        Setting a single value (not in an array) will set the font size for all
        h1-h6 headings to that value:
            headingFontSizes = "2.75rem"

        Font sizes can be specified in pixels or rem, but rem is recommended.
    """,
)

_create_theme_options(
    "headingFontWeights",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        One or more font weights for h1-h6 headings.

        Each weight must be an integer multiple of 50, between 100 and 900
        inclusive. Invalid values are ignored and the default weight is used.

        If no weights are set, Streamlit will use the default weights for h1-h6
        headings. Heading font weights set in [theme] are not inherited by
        [theme.sidebar]. The following weights are used by default:
        [
            700, # h1 (bold)
            600, # h2 (semi-bold)
            600, # h3 (semi-bold)
            600, # h4 (semi-bold)
            600, # h5 (semi-bold)
            600, # h6 (semi-bold)
        ]

        If you specify an array with fewer than six weights, the unspecified
        heading weights will be the default values. For example, you can use
        the following array to set the font weights for h1-h2 headings while
        keeping h3-h6 headings at their default weights:
            headingFontWeights = [800, 700]

        Setting a single value (not in an array) will set the font weight for
        all h1-h6 headings to that value:
            headingFontWeights = 550
    """,
)

_create_theme_options(
    "codeFont",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The font family to use for code (monospace) in the sidebar.

        This can be one of the following:
        - "sans-serif"
        - "serif"
        - "monospace"
        - The `family` value for a custom font table under [[theme.fontFaces]]
        - A URL to a CSS file in the format of "<font name>:<url>" (like
          "'Space Mono':https://fonts.googleapis.com/css2?family=Space+Mono&display=swap")
        - A comma-separated list of these (as a single string) to specify
          fallbacks
    """,
)

_create_theme_options(
    "codeFontSize",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The font size (in pixels or rem) for code blocks and code text.

        This applies to font in code blocks, `st.json`, and `st.help`. It
        doesn't apply to inline code, which is set by default to 0.75em.

        If this isn't set, the code font size will be 0.875rem.
    """,
)

_create_theme_options(
    "codeFontWeight",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The font weight for code blocks and code text.

        This applies to font in inline code, code blocks, `st.json`, and
        `st.help`. This is an integer multiple of 50. Values can be between
        100 and 600, inclusive.

        Streamlit derives heavier code weights from this base (+200 / +300).
        The maximum is 600 so the heaviest derived weight never exceeds 900.

        If this isn't set, the code font weight will be 400 (normal weight).
    """,
    type_=int,
)

_create_theme_options(
    "baseRadius",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The radius used as basis for the corners of most UI elements.

        This can be one of the following:
        - "none"
        - "small"
        - "medium"
        - "large"
        - "full"
        - The number in pixels or rem.

        For example, you can use "10px", "0.5rem", or "2rem". To follow best
        practices, use rem instead of pixels when specifying a numeric size.
    """,
)

_create_theme_options(
    "buttonRadius",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The radius used as basis for the corners of buttons.

        This can be one of the following:
        - "none"
        - "small"
        - "medium"
        - "large"
        - "full"
        - The number in pixels or rem.

        For example, you can use "10px", "0.5rem", or "2rem". To follow best
        practices, use rem instead of pixels when specifying a numeric size.

        If this isn't set, Streamlit uses `theme.baseRadius` instead.
    """,
)

_create_theme_options(
    "paddingTop",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The gap under the header to the first widget in the main content area
        or sidebar.

        Set this as a quoted string in "rem" or "px" (for example "1rem",
        "16px", or "16"). A numeric string without a unit is treated as
        pixels ("16" is 16px; "1.5" is 1.5px). Zero is allowed ("0", "0rem",
        "0px"). An integer or float without quotes is ignored. Negative
        values, percentages, and other CSS units are rejected and fall back to
        the default.

        Prefer rem (for example "1.5rem") so spacing scales with font size.

        Main area: The value is the gap below any visible header chrome
        (toolbar, logo, expand button, top nav). Streamlit adds the header
        height automatically so content clears the overlay. A value of "0"
        places the first widget flush under that chrome (not flush to the top
        of the viewport). Embed options such as show_padding / show_toolbar
        do not override a configured value. In a bare embed with no header
        chrome, the configured value is used alone — very small values
        (including "0") can clip the first element's overlay toolbar. Leave
        this unset for compact embeds that need the default clearance, or use
        a small non-zero gap. Print uses the configured value with no header
        reservation. If unset, Streamlit uses its built-in defaults
        (typically 6rem, or 8rem with top nav).

        Sidebar: The same gap under the sidebar's own chrome (the logo and
        collapse row, plus page navigation when it is shown). Streamlit does
        not add the main header height on top of this value. With page
        navigation, the gap is from the nav to the first widget. Without page
        navigation, the gap is from the header row to the first widget. If
        unset, Streamlit uses its built-in sidebar spacing.
    """,
    type_=str,
)

_create_theme_options(
    "paddingBottom",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The aesthetic bottom inset after the last widget in the main content
        area or sidebar.

        Set this as a quoted string in "rem" or "px" (for example "2rem" or
        "32px"). A numeric string without a unit is treated as pixels. Zero
        is allowed. An integer or float without quotes is ignored. Negative
        values, percentages, and other CSS units are rejected and fall back
        to the default.

        When set, this replaces Streamlit's built-in bottom spacing: typically
        10rem in the main area with no st.bottom content (or 1rem when
        st.bottom is present), and 6rem in the sidebar. Sticky st.bottom
        content is not affected. Horizontal padding is not configurable yet.
        If unset, Streamlit uses its built-in defaults.
    """,
    type_=str,
)

_create_theme_options(
    "borderColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The color of the border around elements.
    """,
)

_create_theme_options(
    "dataframeBorderColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The color of the border around dataframes and tables.

        If this isn't set and `theme.borderColor` is set, Streamlit uses a
        lighter version of `theme.borderColor`. If neither is set, Streamlit
        uses the theme's default dataframe border color. If
        `backgroundColor`, `secondaryBackgroundColor`, or `primaryColor`
        differs from the base theme and neither border is set, Streamlit
        derives a light border from text color.
    """,
)

_create_theme_options(
    "dataframeHeaderBackgroundColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The background color of the dataframe's header.

        This color applies to all non-interior cells of the dataframe. This
        includes the header row, the row-selection column (if present), and
        the bottom row of data editors with a dynamic number of rows. If this
        isn't set, Streamlit uses the theme's default dataframe header
        background. If `backgroundColor`, `secondaryBackgroundColor`, or
        `primaryColor` differs from the base theme, Streamlit derives the
        fill from those colors.
    """,
)

_create_theme_options(
    "dataframeHeaderTextColor",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        The text color of the dataframe's header.

        This color applies to column headers, grouped column headers, and
        header icons such as sort and edit. It doesn't apply to the text in
        body cells. If this is set, Streamlit uses it as-is. If it isn't
        set, Streamlit uses a faded version of `theme.textColor` (the
        configured `textColor`, or the theme default if `textColor` is also
        unset). When a column is selected, its header text and icons stay
        white, matching existing selection behavior.
    """,
)

_create_theme_options(
    "showWidgetBorder",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        Whether to show a border around input widgets.

        If this is unset or `true`, Streamlit draws widget borders using
        `borderColor`. Set it to `false` to hide them.
    """,
    type_=bool,
)

_create_theme_options(
    "showSidebarBorder",
    categories=["theme"],
    description="""
        Whether to show a vertical separator between the sidebar and the main
        content area.

        If this is unset or `true`, Streamlit shows the separator. Set it to
        `false` to hide it.
    """,
    type_=bool,
)


_create_theme_options(
    "chartCategoricalColors",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        An array of colors to use for categorical chart data.

        This is a list of one or more color strings which are applied in order
        to categorical data. These colors apply to Plotly, Altair, and
        Vega-Lite charts.

        Invalid colors are skipped, and colors repeat cyclically if there are
        more categories than colors. If no chart categorical colors are set,
        Streamlit uses a default set of colors.

        This option can be set in ``[theme]``, ``[theme.light]``,
        ``[theme.dark]``, and the corresponding sidebar sections. Unset
        sections inherit from ``[theme]``.

        For light themes, the following colors are the default:
        [
            "#0068c9", # blue80
            "#83c9ff", # blue40
            "#ff2b2b", # red80
            "#ffabab", # red40
            "#29b09d", # blueGreen80
            "#7defa1", # green40
            "#ff8700", # orange80
            "#ffd16a", # orange50
            "#6d3fc0", # purple80
            "#d5dae5", # gray40
        ]
        For dark themes, the following colors are the default:
        [
            "#83c9ff", # blue40
            "#0068c9", # blue80
            "#ffabab", # red40
            "#ff2b2b", # red80
            "#7defa1", # green40
            "#29b09d", # blueGreen80
            "#ffd16a", # orange50
            "#ff8700", # orange80
            "#6d3fc0", # purple80
            "#d5dae5", # gray40
        ]
    """,
)

_create_theme_options(
    "chartSequentialColors",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        An array of ten colors to use for sequential or continuous chart data.

        The ten colors create a gradient color scale. These colors apply to
        Plotly, Altair, and Vega-Lite charts.

        Invalid color strings are skipped. If there are not exactly ten
        valid colors specified, Streamlit uses a default set of colors.

        This option can be set in ``[theme]``, ``[theme.light]``,
        ``[theme.dark]``, and the corresponding sidebar sections. Unset
        sections inherit from ``[theme]``.

         For light themes, the following colors are the default:
        [
            "#e4f5ff", #blue10
            "#c7ebff", #blue20
            "#a6dcff", #blue30
            "#83c9ff", #blue40
            "#60b4ff", #blue50
            "#3d9df3", #blue60
            "#1c83e1", #blue70
            "#0068c9", #blue80
            "#0054a3", #blue90
            "#004280", #blue100
        ]
        For dark themes, the following colors are the default:
        [
            "#004280", #blue100
            "#0054a3", #blue90
            "#0068c9", #blue80
            "#1c83e1", #blue70
            "#3d9df3", #blue60
            "#60b4ff", #blue50
            "#83c9ff", #blue40
            "#a6dcff", #blue30
            "#c7ebff", #blue20
            "#e4f5ff", #blue10
        ]
    """,
)

_create_theme_options(
    "chartDivergingColors",
    categories=[
        "theme",
        CustomThemeCategories.SIDEBAR,
        CustomThemeCategories.LIGHT,
        CustomThemeCategories.DARK,
        CustomThemeCategories.LIGHT_SIDEBAR,
        CustomThemeCategories.DARK_SIDEBAR,
    ],
    description="""
        An array of ten colors to use for diverging chart data.

        The ten colors create a diverging color scale, typically used for data
        with a meaningful midpoint. These colors apply to Plotly, Altair, and
        Vega-Lite charts. ECharts charts with the Streamlit theme use them for
        visual maps whose range is centered on zero.

        Invalid color strings are skipped. If there are not exactly ten
        valid colors specified, Streamlit uses a default set of colors.

        This option can be set in ``[theme]``, ``[theme.light]``,
        ``[theme.dark]``, and the corresponding sidebar sections. Unset
        sections inherit from ``[theme]``.

        The default colors are:
        [
            "#7d353b", #red100
            "#bd4043", #red90
            "#ff4b4b", #red70
            "#ff8c8c", #red50
            "#ffc7c7", #red30
            "#a6dcff", #blue30
            "#60b4ff", #blue50
            "#1c83e1", #blue70
            "#0054a3", #blue90
            "#004280", #blue100
        ]
    """,
)

# Config Section: Secrets #

_create_section("secrets", "Secrets configuration.")


@_create_option("secrets.files", multiple=True)
def _secrets_files() -> list[str]:
    """List of locations where secrets are searched.

    An entry can be a path to a TOML file or directory path where
    Kubernetes style secrets are saved. Order is important, import is
    first to last, so secrets in later files will take precedence over
    earlier ones.
    """
    return get_config_files("secrets.toml")


def get_where_defined(key: str) -> str:
    """Indicate where (e.g. in which file) this option was defined.

    Parameters
    ----------
    key : str
        The config option key of the form "section.optionName"

    """
    with _config_lock:
        config_options = get_config_options()

        if key not in config_options:
            msg = f'Config key "{key}" not defined.'
            raise RuntimeError(msg)
        return config_options[key].where_defined


def _is_unset(option_name: str) -> bool:
    """Check if a given option has not been set by the user.

    Parameters
    ----------
    option_name : str
        The option to check


    Returns
    -------
    bool
        True if the option has not been set by the user.

    """
    return get_where_defined(option_name) == ConfigOption.DEFAULT_DEFINITION


def is_manually_set(option_name: str) -> bool:
    """Check if a given option was actually defined by the user.

    Parameters
    ----------
    option_name : str
        The option to check


    Returns
    -------
    bool
        True if the option has been set by the user.

    """
    return get_where_defined(option_name) not in {
        ConfigOption.DEFAULT_DEFINITION,
        ConfigOption.STREAMLIT_DEFINITION,
    }


def show_config() -> None:
    """Print all config options to the terminal."""
    with _config_lock:
        if _config_options is None:
            raise RuntimeError(
                "_config_options should always be populated here. This should never happen."
            )
        config_util.show_config(_section_descriptions, _config_options)


# Load Config Files #


def _set_option(key: str, value: Any, where_defined: str) -> None:
    """Set a config option by key / value pair.

    This function assumes that the _config_options dictionary has already been
    populated and thus should only be used within this file and by tests.

    Parameters
    ----------
    key : str
        The key of the option, like "logger.level".
    value
        The value of the option.
    where_defined : str
        Tells the config system where this was set.

    """
    if _config_options is None:
        raise RuntimeError("_config_options should always be populated here.")

    if key not in _config_options:
        # Import logger locally to prevent circular references
        from streamlit.logger import get_logger

        logger: Final = get_logger(__name__)

        logger.warning(
            '"%s" is not a valid config option. If you previously had this config '
            "option set, it may have been removed.",
            key,
        )

    else:
        _config_options[key].set_value(value, where_defined)


def _convert_env_var_value(config_option: ConfigOption, raw_value: str) -> Any:
    """Convert an environment variable string the way `streamlit run` does.

    `streamlit run` reads these variables through Click, so this uses Click's
    parameter types to keep both entry points in agreement.

    Raises
    ------
    click.BadParameter
        If the value cannot be converted. The message matches the one
        `streamlit run` prints.
    """
    import click
    from click.types import convert_type

    click_type = convert_type(config_option.type)
    try:
        if config_option.multiple:
            return tuple(
                click_type.convert(item, None, None)
                for item in click_type.split_envvar_value(raw_value)
            )
        return click_type.convert(raw_value, None, None)
    except click.BadParameter as exc:
        raise click.BadParameter(
            exc.message,
            param_hint=f"'--{config_option.key}' (env var: '{config_option.env_var}')",
        ) from None


def _update_config_with_env_vars(
    config_options: dict[str, ConfigOption],
    overridden_keys: Collection[str] = (),
    previous_options: dict[str, ConfigOption] | None = None,
) -> None:
    """Update the config system by parsing the environment variables.

    This should only be called from get_config_options.

    - Sensitive options are stored as raw strings.
    - Skips unset or empty variables, and options in `overridden_keys`.
      `get_config_options` applies those afterward from CLI flags or
      `App.run(config=...)`.
    - Converts other options to their declared type, as `streamlit run` does.
      A value that cannot be converted is logged and not applied.
    - On Emscripten without click, logs a warning and skips the options that
      need converting.

    This function only logs invalid values, so a config reload cannot crash a
    running server; `_validate_env_vars` raises for them at startup. On a
    reload, an option keeps the value it previously loaded from the same
    variable, if any. Otherwise it keeps its config file or default value.
    """
    for opt_name, opt_val in config_options.items():
        env_var_value = os.environ.get(opt_val.env_var)
        if opt_val.sensitive:
            if env_var_value is not None:
                _set_option(opt_name, env_var_value, _DEFINED_BY_ENV_VAR)
            continue

        if not env_var_value or opt_name in overridden_keys:
            continue
        # Import click only once a value needs converting, so a config parse
        # without STREAMLIT_* variables does not depend on the CLI library.
        try:
            import click
        except ImportError:
            # Browser hosts may leave click out. Everywhere else it is a required
            # dependency, so fail instead of ignoring the user's settings.
            if not env_util.IS_EMSCRIPTEN:
                raise
            _LOGGER.warning(
                "Ignoring environment variable %s because click is not installed. "
                "Install click, or set the option in .streamlit/config.toml instead.",
                opt_val.env_var,
            )
            continue

        try:
            converted_value = _convert_env_var_value(opt_val, env_var_value)
        except click.BadParameter as exc:
            # Log without a traceback: the message already names the variable
            # and the bad value.
            _LOGGER.error(  # noqa: TRY400
                "Invalid environment variable, not applying it: %s",
                exc.format_message(),
            )
            previous = (previous_options or {}).get(opt_name)
            if previous is not None and previous.where_defined == _DEFINED_BY_ENV_VAR:
                _set_option(opt_name, previous.value, _DEFINED_BY_ENV_VAR)
            continue
        # An empty multi-value result means unset, as in `streamlit run`.
        # Keep 0 and False.
        if converted_value != ():
            _set_option(opt_name, converted_value, _DEFINED_BY_ENV_VAR)


def _validate_env_vars(overridden_keys: Collection[str] = ()) -> None:
    """Raise if an environment variable for a non-sensitive option is invalid.

    Skips options in `overridden_keys`, and options already loaded from
    `options_from_flags` (CLI flags or `App.run(config=...)`), because the
    environment variable has no effect on them. On Emscripten, does nothing if
    click isn't installed, because `_update_config_with_env_vars` skips the
    variables then.

    Raises
    ------
    click.BadParameter
        For the first invalid value, with the message `streamlit run` prints.
    """
    loaded_options = _config_options or {}
    for opt_name, opt_val in _config_options_template.items():
        if opt_val.sensitive or opt_name in overridden_keys:
            continue
        env_var_value = os.environ.get(opt_val.env_var)
        if not env_var_value:
            continue
        loaded_option = loaded_options.get(opt_name)
        if loaded_option is not None and loaded_option.where_defined == (
            _DEFINED_BY_FLAG
        ):
            continue
        try:
            _convert_env_var_value(opt_val, env_var_value)
        except ImportError:
            if not env_util.IS_EMSCRIPTEN:
                raise
            return


def _is_valid_theme_section(section_path: str) -> bool:
    """Check if a theme section path follows valid nesting rules, returns True if valid, False otherwise.

    Valid patterns: theme.sidebar, theme.light, theme.dark, theme.light.sidebar, theme.dark.sidebar
    Invalid patterns: theme.sidebar.light, theme.sidebar.dark, theme.light.dark, theme.dark.light, etc.

    Parameters
    ----------
    section_path : str
        The dot-separated theme section path (e.g., "theme.light.sidebar").
        Will always have at least 2 parts and start with "theme".
    """
    parts = section_path.split(".")

    # theme.sidebar/light/dark is valid (2 parts: "theme" + section)
    if len(parts) == 2:
        return parts[1] in {
            CustomThemeCategories.SIDEBAR.value,
            CustomThemeCategories.LIGHT.value,
            CustomThemeCategories.DARK.value,
        }

    # theme.light.sidebar/theme.dark.sidebar are the only valid 3-part patterns
    if len(parts) == 3:
        # Only allow light/dark as the middle level, with sidebar as the final level
        if parts[1] in {
            CustomThemeCategories.LIGHT.value,
            CustomThemeCategories.DARK.value,
        }:
            return parts[2] == CustomThemeCategories.SIDEBAR.value
        # sidebar cannot have nested sections (theme.sidebar.light/dark)
        return False

    # Any nesting with 4+ parts is invalid (e.g., theme.light.sidebar.dark)
    return False


def _update_config_with_toml(raw_toml: str, where_defined: str) -> None:
    """Update the config system by parsing this string.

    This should only be called from get_config_options.

    Parameters
    ----------
    raw_toml : str
        The TOML file to parse to update the config values.
    where_defined : str
        Tells the config system where this was set.

    """
    try:
        import tomllib

        parsed_config_file = tomllib.loads(raw_toml)
    except Exception:
        # Catching any parsing exception to prevent this from breaking our
        # config change watcher logic.
        _LOGGER.exception(
            "Error parsing config toml. This is most likely due to a syntax error "
            "in the config.toml file. Please fix it and try again.",
        )
        return

    def process_section(section_path: str, section_data: dict[str, Any]) -> None:
        """Recursively process nested sections of the config file.

        Parameters
        ----------
        section_path : str
            The dot-separated path to the current section (e.g., "server" or "theme")
        section_data : dict[str, Any]
            The dictionary containing configuration values for this section

        Notes
        -----
        TOML's hierarchical structure gets parsed into nested dictionaries.
        For example:
            [main]
            option = "value"

            [main.subsection]
            another = "value2"

        Will be loaded by the TOML parser as:
            {
                "main": {
                    "option": "value",
                    "subsection": {
                        "another": "value2"
                    }
                }
            }

        This function traverses these nested dictionaries and converts them
        to dot-notation config options.
        """

        for name, value in section_data.items():
            option_name = f"{section_path}.{name}"
            # Only check for nested sections when we're already in a theme section
            if section_path.startswith("theme") and name in {
                CustomThemeCategories.SIDEBAR.value,
                CustomThemeCategories.LIGHT.value,
                CustomThemeCategories.DARK.value,
            }:
                # Validate the theme section before processing
                if not _is_valid_theme_section(option_name):
                    raise StreamlitInvalidThemeSectionError(
                        option_name=option_name,
                    )
                process_section(option_name, value)
            else:
                # It's a regular config option, set it
                _set_option(option_name, _maybe_read_env_variable(value), where_defined)

    for section, options in parsed_config_file.items():
        process_section(section, options)


def _maybe_read_env_variable(value: Any) -> Any:
    """If value is "env:foo", return value of environment variable "foo".

    If value is not in the shape above, returns the value right back.

    Parameters
    ----------
    value : any
        The value to check

    Returns
    -------
    any
        Either returns value right back, or the value of the environment
        variable.

    """
    if isinstance(value, str) and value.startswith("env:"):
        var_name = value[len("env:") :]
        env_var = os.environ.get(var_name)

        if env_var is None:
            # Import logger locally to prevent circular references
            from streamlit.logger import get_logger

            logger: Final = get_logger(__name__)

            logger.error("No environment variable called %s", var_name)
        else:
            return _maybe_convert_to_number(env_var)

    return value


def _maybe_convert_to_number(v: Any) -> Any:
    """Convert v to int or float, or leave it as is."""
    try:
        return int(v)
    except Exception:  # noqa: S110
        pass

    try:
        return float(v)
    except Exception:  # noqa: S110
        pass

    return v


# Allow outside modules to wait for the config file to be parsed before doing
# something.
_on_config_parsed = Signal()


def get_config_files(file_name: str) -> list[str]:
    """Return the list of config files (e.g. config.toml or secrets.toml) to be parsed.

    Order is important, import is first to last, so options in later files
    will take precedence over earlier ones.
    """
    # script-level config files overwrite project-level config
    # files, which in turn overwrite global config files.
    config_files = [
        file_util.get_streamlit_file_path(file_name),
        file_util.get_project_streamlit_file_path(file_name),
    ]

    if _main_script_path is not None:
        script_level_config = file_util.get_main_script_streamlit_file_path(
            _main_script_path, file_name
        )
        if script_level_config not in config_files:
            # We need to append the script-level config file to the list
            # so that it overwrites project & global level config files:
            config_files.append(script_level_config)

    return config_files


def get_config_options(
    force_reparse: bool = False, options_from_flags: dict[str, Any] | None = None
) -> dict[str, ConfigOption]:
    """Create and return a dict mapping config option names to their values,
    returning a cached dict if possible.

    Config option values are sourced from the following locations. Values
    set in locations further down the list overwrite those set earlier.
      1. default values defined in this file
      2. the global `~/.streamlit/config.toml` file
      3. per-project `$CWD/.streamlit/config.toml` files
      4. environment variables such as `STREAMLIT_SERVER_PORT`
      5. command line flags passed to `streamlit run`

    Parameters
    ----------
    force_reparse : bool
        Force config files to be parsed so that we pick up any changes to them.

    options_from_flags : dict[str, any] or None
        Config options that we received via CLI flag.

    Returns
    -------
    dict[str, ConfigOption]
        An ordered dict that maps config option names to their values.
    """
    global _config_options  # noqa: PLW0603

    if not options_from_flags:
        options_from_flags = {}

    # Avoid grabbing the lock in the case where there's nothing for us to do.
    config_options = _config_options
    if config_options and not force_reparse:
        return config_options

    with _config_lock:
        # Short-circuit if config files were parsed while we were waiting on
        # the lock.
        if _config_options and not force_reparse:
            return _config_options

        old_options = _config_options
        _config_options = copy.deepcopy(_config_options_template)

        # Values set in files later in the CONFIG_FILENAMES list overwrite those
        # set earlier.
        config_files = get_config_files("config.toml")
        for filename in config_files:
            if not os.path.exists(filename):
                continue

            with open(filename, encoding="utf-8") as file:
                file_contents = file.read()

            _update_config_with_toml(file_contents, filename)

        _update_config_with_env_vars(
            _config_options,
            overridden_keys=options_from_flags.keys(),
            previous_options=old_options,
        )

        for opt_name, opt_val in options_from_flags.items():
            _set_option(opt_name, opt_val, _DEFINED_BY_FLAG)

        # Handle theme inheritance if theme.base points to a file
        # This happens AFTER all config sources (files, env vars, flags) are processed
        # so theme.base can be set via any of those
        config_util.process_theme_inheritance(
            _config_options, _config_options_template, _set_option, config_files
        )

        if old_options and config_util.server_option_changed(
            old_options, _config_options
        ):
            # Import logger locally to prevent circular references.
            from streamlit.logger import get_logger

            logger: Final = get_logger(__name__)
            logger.warning(
                "An update to the [server] config option section was detected."
                " To have these changes be reflected, please restart streamlit."
            )

        _on_config_parsed.send()
        return _config_options


def _check_conflicts() -> None:
    # Node-related conflicts

    # When using the Node server, we must always connect to 8501 (this is
    # hard-coded in JS). Otherwise, the browser would decide what port to
    # connect to based on window.location.port, which in dev is going
    # to be 3000.

    # Import logger locally to prevent circular references
    from streamlit.logger import get_logger

    logger: Final = get_logger(__name__)

    # Validate this option at config-load time so an invalid value is reported as a
    # config error instead of failing later during Runtime construction.
    try:
        byte_util.config_max_cache_data_size_to_bytes(
            get_option("server.maxCacheDataSize")
        )
    except StreamlitAPIException as exc:
        raise RuntimeError(str(exc)) from exc

    if get_option("global.developmentMode"):
        if not _is_unset("server.port"):
            raise RuntimeError(
                "server.port does not work when global.developmentMode is true."
            )

        if not _is_unset("browser.serverPort"):
            raise RuntimeError(
                "browser.serverPort does not work when global.developmentMode is true."
            )

    # Tell the operator when Streamlit does not limit cross-origin access.
    if get_option("server.enableXsrfProtection") and not get_option(
        "server.enableCORS"
    ):
        logger.warning(
            """
'server.enableCORS=false' tells Streamlit not to limit cross-origin access.
Streamlit sends the header 'Access-Control-Allow-Origin: *', except on the file
upload routes, which stay pinned to the app address and still require a valid
XSRF token.
Streamlit also accepts a WebSocket connection from any origin.
Streamlit does not set 'server.enableCORS' to 'true' for you.
'server.enableXsrfProtection=true' does not stop a cross-origin WebSocket
connection, because Streamlit does not need a valid XSRF token to open one.

To limit cross-origin access, do these steps:
  1. Set 'server.enableCORS=true'.
  2. Put the origins that you trust in 'server.corsAllowedOrigins'.

'server.allowedHosts' can also limit the hostnames that Streamlit accepts on a
WebSocket connection.
"""
        )
    elif get_option("global.developmentMode") and get_option("server.enableCORS"):
        # Development mode only relaxes the header, not the WebSocket origin
        # check, so this is a note for contributors rather than a warning.
        logger.debug(
            "'global.developmentMode=true' makes Streamlit send the header "
            "'Access-Control-Allow-Origin: *', because the Vite dev server and "
            "the Streamlit server use different ports. Streamlit still limits "
            "the origins of WebSocket connections."
        )

    # Validate the XSRF cookie SameSite value. We explicitly require a string
    # so that a non-string value (e.g. a None from TOML "null") is rejected
    # instead of being coerced via str() into a valid-looking "none".
    xsrf_cookie_same_site = get_option("server.xsrfCookieSameSite")
    if not isinstance(
        xsrf_cookie_same_site, str
    ) or xsrf_cookie_same_site.lower() not in {"lax", "strict", "none"}:
        raise RuntimeError(
            "Invalid value for config option server.xsrfCookieSameSite: "
            f'"{xsrf_cookie_same_site}". '
            'Valid values are "lax", "strict", and "none".'
        )

    # Partitioned only matters for cookies sent cross-site, which requires
    # SameSite=None, so reject combinations where it would silently do nothing.
    # As with SameSite, require a real bool rather than coercing.
    xsrf_cookie_partitioned = get_option("server.xsrfCookiePartitioned")
    if not isinstance(xsrf_cookie_partitioned, bool):
        raise RuntimeError(
            "Invalid value for config option server.xsrfCookiePartitioned: "
            f'"{xsrf_cookie_partitioned}". Valid values are true and false.'
        )
    if xsrf_cookie_partitioned and xsrf_cookie_same_site.lower() != "none":
        raise RuntimeError(
            "The config option 'server.xsrfCookiePartitioned=true' requires "
            "'server.xsrfCookieSameSite=\"none\"'. Browsers never send a Lax "
            "or Strict cookie in a cross-site context, so a partitioned cookie "
            "would have no effect."
        )

    # The view declares this URL's origin to the chat host, which lets it load
    # from nowhere else, so a relative URL would leave the view blank.
    agent_view_assets_url = get_option("server.agentViewAssetsUrl")
    if agent_view_assets_url:
        assets_parts = urlsplit(str(agent_view_assets_url))
        # A chat host served over https blocks scripts and stylesheets from a
        # plain http origin as mixed content, so http is only usable for a
        # loopback host.
        is_loopback = assets_parts.hostname in {"localhost", "127.0.0.1", "::1"}
        if not assets_parts.hostname or not (
            assets_parts.scheme == "https"
            or (assets_parts.scheme == "http" and is_loopback)
        ):
            raise RuntimeError(
                "Invalid value for config option server.agentViewAssetsUrl: "
                f'"{agent_view_assets_url}". It must be an absolute https URL, '
                "or an http URL whose host is localhost, 127.0.0.1 or [::1]."
            )
        # The view appends file names to the URL, which a query string or a
        # fragment would break, and the view's document carries the URL, so
        # credentials in it would reach every host that reads the document.
        if (
            "@" in assets_parts.netloc
            or "?" in str(agent_view_assets_url)
            or "#" in str(agent_view_assets_url)
        ):
            raise RuntimeError(
                "Invalid value for config option server.agentViewAssetsUrl. It "
                "must not contain credentials (user:password@), a query string "
                "or a fragment."
            )

    if get_option("server.enableAgentMcpApps") and not get_option(
        "server.enableAgentApi"
    ):
        logger.warning(
            "The config option 'server.enableAgentMcpApps' has no effect "
            "because 'server.enableAgentApi' is off. Enable "
            "'server.enableAgentApi' to serve the MCP Apps view."
        )

    # Warn about combinations where SameSite="none" silently has no effect or
    # requires additional setup, to avoid hard-to-debug misconfigurations.
    if xsrf_cookie_same_site.lower() == "none":
        # XSRF protection can also be enabled implicitly by an [auth] section
        # in secrets, not just server.enableXsrfProtection — use
        # is_xsrf_enabled() to check both paths. Imported locally to avoid
        # a circular import.
        from streamlit.web.server.server_util import is_xsrf_enabled

        if not is_xsrf_enabled():
            logger.warning(
                "The config option 'server.xsrfCookieSameSite=\"none\"' has no "
                "effect because XSRF protection is disabled, so no XSRF cookie "
                "is set. Enable it via 'server.enableXsrfProtection' or an "
                "[auth] section in your secrets."
            )
        elif not get_option("server.sslCertFile"):
            logger.warning(
                "The config option 'server.xsrfCookieSameSite=\"none\"' marks "
                "the XSRF cookie as 'Secure', so your app must be served over "
                "HTTPS (either directly via 'server.sslCertFile' or through a "
                "TLS-terminating proxy). Otherwise, browsers will drop the "
                "cookie and cross-origin embedding (e.g. st.file_uploader in an "
                "iframe) will not work."
            )


def _set_development_mode() -> None:
    development.is_development_mode = get_option("global.developmentMode")


def _parse_trusted_user_headers() -> None:
    """Convert string-valued server.trustedUserHeaders to a dict.

    If server.trustedUserHeaders is configured from an environment variable or from
    the CLI, it will be a JSON string. Parse this and set the value to the resulting
    dict, after validation.
    """
    options = get_config_options()
    trusted_user_headers = options["server.trustedUserHeaders"]
    if isinstance(trusted_user_headers.value, str):
        try:
            parsed_value = json.loads(trusted_user_headers.value)
            # Validate that this is an object with string values.
            if not isinstance(parsed_value, dict):
                # Config validation is using RuntimeError deliberately; ignore warning
                # about making this TypeError.
                # ruff: noqa: TRY004
                raise RuntimeError("server.trustedUserHeaders JSON must be an object")
            for json_key, json_value in parsed_value.items():
                if not isinstance(json_value, str):
                    raise RuntimeError(
                        "server.trustedUserHeaders JSON must only have string values. "
                        f'got bad value for key "{json_key}": {json_value}'
                    )
            set_option(
                "server.trustedUserHeaders",
                parsed_value,
                where_defined=trusted_user_headers.where_defined,
            )
        except json.JSONDecodeError as jde:
            raise RuntimeError(
                f"bad JSON value for server.trustedUserHeaders: {jde.msg}"
            )

    # Fetch the latest value, since we might've updated it from JSON.
    final_config_value = options["server.trustedUserHeaders"].value
    # Ensure no user keys are duplicated.
    values = set()
    bad_keys = []
    for user_key in final_config_value.values():
        if user_key in values:
            bad_keys.append(user_key)
        values.add(user_key)

    if bad_keys:
        raise RuntimeError(
            f"server.trustedUserHeaders had multiple mappings for user key(s) {bad_keys}"
        )


_RESERVED_METRICS_USER_ATTRIBUTES: Final = frozenset({"type"})
# Valid OpenMetrics label name: ASCII letter/underscore followed by letters,
# digits, or underscores. Attribute names become metric label names, so an
# invalid name would emit malformed metrics.
_METRICS_LABEL_NAME_RE: Final = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _check_metrics_user_attributes() -> None:
    """Validate server.unsafeMetricsUserAttributes at config-load time.

    Rejects non-string entries, the reserved label name ``type`` (the event-type
    discriminator on the user_session_events family, which a user attribute must
    not shadow) and any name that is not a valid OpenMetrics label name (which
    would otherwise produce malformed metrics on the endpoint).
    """
    attrs = get_option("server.unsafeMetricsUserAttributes")
    if not attrs:
        return
    non_strings = [name for name in attrs if not isinstance(name, str)]
    if non_strings:
        raise RuntimeError(
            "server.unsafeMetricsUserAttributes must contain only strings; got "
            f"invalid entries {non_strings}."
        )
    reserved = sorted(set(attrs) & _RESERVED_METRICS_USER_ATTRIBUTES)
    if reserved:
        raise RuntimeError(
            "server.unsafeMetricsUserAttributes may not include the reserved label "
            f"name(s) {reserved}; 'type' is used as the event-type discriminator."
        )
    invalid = [name for name in attrs if not _METRICS_LABEL_NAME_RE.match(name)]
    if invalid:
        raise RuntimeError(
            "server.unsafeMetricsUserAttributes contains invalid label name(s) "
            f"{invalid}; names must match [a-zA-Z_][a-zA-Z0-9_]* to be valid "
            "OpenMetrics labels."
        )


def on_config_parsed(
    func: Callable[[], None], force_connect: bool = False, lock: bool = False
) -> Callable[[], None]:
    """Wait for the config file to be parsed then call func.

    If the config file has already been parsed, just calls func immediately
    unless force_connect is set.

    Parameters
    ----------
    func : Callable[[], None]
        A function to run on config parse.

    force_connect : bool
        Wait until the next config file parse to run func, even if config files
        have already been parsed.

    lock : bool
        If set, grab _config_lock before running func.

    Returns
    -------
    Callable[[], None]
        A function that the caller can use to deregister func.
    """

    # We need to use the same receiver when we connect or disconnect on the
    # Signal. If we don't do this, then the registered receiver won't be released
    # leading to a memory leak because the Signal will keep a reference of the
    # callable argument. When the callable argument is an object method, then
    # the reference to that object won't be released.
    def receiver(_: Any) -> None:
        func_with_lock()

    def disconnect() -> None:
        _on_config_parsed.disconnect(receiver)

    def func_with_lock() -> None:
        if lock:
            with _config_lock:
                func()
        else:
            func()

    if force_connect or not _config_options:
        # weak=False so that we have control of when the on_config_parsed
        # callback is deregistered.
        _on_config_parsed.connect(receiver, weak=False)
    else:
        func_with_lock()

    return disconnect


# Run _check_conflicts only once the config file is parsed in order to avoid
# loops. We also need to grab the lock when running _check_conflicts since it
# may edit config options based on the values of other config options.
on_config_parsed(_check_conflicts, lock=True)
on_config_parsed(_set_development_mode)
# Update server.trustedUserHeaders from any JSON string that was set. Take out the
# lock, since this is mutating the config.
on_config_parsed(_parse_trusted_user_headers, lock=True)
# Reject reserved label names in server.unsafeMetricsUserAttributes. No lock needed
# since this only reads the config, it does not mutate it.
on_config_parsed(_check_metrics_user_attributes)
