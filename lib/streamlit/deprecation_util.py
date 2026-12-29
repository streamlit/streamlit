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

import contextlib
import functools
import linecache
import logging
import os
import sys
import warnings
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Final, TypeVar, cast

import streamlit
from streamlit import config
from streamlit.errors import StreamlitDeprecationWarning
from streamlit.logger import get_logger
from streamlit.util import calc_hash

if TYPE_CHECKING:
    from types import FrameType

_LOGGER: Final = get_logger(__name__)

TFunc = TypeVar("TFunc", bound=Callable[..., Any])
TObj = TypeVar("TObj", bound=object)

# Set to track which deprecation warnings have been shown (by message hash)
# when show_once=True is used
_shown_warnings: set[str] = set()

# Call sites this server already reported, as (filename, line, message). ``None``
# outside a server, where Python's own ``warnings`` behavior applies.
_reported_call_sites: set[tuple[str, int, str]] | None = None

# The filter this server added to Python's warning filters, if any.
_server_filter: tuple[Any, ...] | None = None


def _active_warning_filters() -> list[tuple[Any, ...]]:
    """Return the list of warning filters that applies to the current context."""
    # Python 3.14+ can keep filters per context, and `warnings.filters` then only has
    # the global ones.
    get_filters = getattr(warnings, "_get_filters", lambda: warnings.filters)
    return cast("list[tuple[Any, ...]]", get_filters())


def configure_server_deprecation_warnings() -> None:
    """Set up how a Streamlit server reports deprecation warnings.

    Python hides ``DeprecationWarning`` outside of the main script by default. A
    server shows Streamlit's own deprecations for all app modules, unless the user
    configured warnings with ``-W`` or ``PYTHONWARNINGS``, or raised
    ``logger.level`` above "warning".

    A server also reports each call site only once. Python's own deduplication
    can't do this: every rerun executes the script in a new module, and libraries
    such as pandas reset it whenever they use ``warnings.catch_warnings``.

    Filters that code installs before the server starts are overridden. Use ``-W``,
    ``PYTHONWARNINGS``, or a filter in the app script instead.

    Deprecations never raise on a server, even with an "error" filter. See
    ``_warn_at_caller``.
    """
    global _reported_call_sites, _server_filter  # noqa: PLW0603
    _reported_call_sites = set()

    if not sys.warnoptions:
        warnings.filterwarnings(
            "default" if _LOGGER.isEnabledFor(logging.WARNING) else "ignore",
            category=StreamlitDeprecationWarning,
        )
        _server_filter = _active_warning_filters()[0]


def reset_server_deprecation_warnings() -> None:
    """Return to the behavior outside a server once an in-process server stops.

    Without this, a test that starts ``st.App`` would hide deprecations from later
    tests in the same process.
    """
    global _reported_call_sites, _server_filter  # noqa: PLW0603
    _reported_call_sites = None

    if _server_filter is not None:
        # Python has no public API to remove a single filter.
        with contextlib.suppress(ValueError):
            _active_warning_filters().remove(_server_filter)
        _server_filter = None
        # Makes Python apply its filters again to lines it already reported.
        with warnings.catch_warnings():
            pass


def _warn_at_caller(message: str) -> None:
    """Emit a ``StreamlitDeprecationWarning`` that points at the code calling Streamlit.

    On a server, report each call site once, and log the message instead of raising it
    under an "error" filter.
    """
    # `warnings.warn(skip_file_prefixes=...)` does this too, but needs Python 3.12.
    frame: FrameType = sys._getframe()
    # Use the code object's path instead of `__file__`. In a precompiled wheel, as used
    # by stlite, code objects keep the relative path from build time.
    streamlit_dir = os.path.dirname(frame.f_code.co_filename) + os.sep
    while frame.f_back and frame.f_code.co_filename.startswith(streamlit_dir):
        frame = frame.f_back

    filename = frame.f_code.co_filename
    lineno = frame.f_lineno or 0
    call_site = (filename, lineno, message)
    if _reported_call_sites is not None and call_site in _reported_call_sites:
        return

    # The warning prints the source line, which is outdated if the app was edited.
    linecache.checkcache(filename)
    try:
        warnings.warn_explicit(
            message,
            StreamlitDeprecationWarning,
            filename,
            lineno,
            # Python drops the warning if this is None. `warnings.warn` has the same default.
            module=frame.f_globals.get("__name__") or "<string>",
            registry=frame.f_globals.setdefault("__warningregistry__", {}),
        )
    except StreamlitDeprecationWarning:
        if _reported_call_sites is None:
            raise
        # Except on free-threaded Python 3.14+, all threads share warning filters by
        # default. An "error" filter that one session sets temporarily must not break
        # other sessions.
        _LOGGER.warning("%s:%s: %s", filename, lineno, message)

    if _reported_call_sites is not None:
        _reported_call_sites.add(call_site)


def _error_details_in_browser_enabled() -> bool:
    """True if we should print deprecation warnings to the browser.

    Deprecation warnings are only shown when showErrorDetails is set to "full"
    or the legacy True value. All other values ("stacktrace", "type", "none",
    False) hide deprecation warnings in the browser.
    """
    show_error_details = config.get_option("client.showErrorDetails")
    return (
        show_error_details == config.ShowErrorDetailsConfigOptions.FULL
        or config.ShowErrorDetailsConfigOptions.is_true_variation(show_error_details)
    )


def show_deprecation_warning(
    message: str, show_in_browser: bool = True, show_once: bool = False
) -> None:
    """Show a deprecation warning message.

    This emits a ``StreamlitDeprecationWarning`` that points at the code calling
    Streamlit. A server prints it to the terminal once per call site.

    Parameters
    ----------
    message : str
        The deprecation warning message.
    show_in_browser : bool, default=True
        Whether to show the deprecation warning in the browser. When this is True,
        we will show the deprecation warning in the browser only if the user has
        set `client.showErrorDetails` to "full" or the legacy True value. All
        other values ("stacktrace", "type", "none", False) will hide deprecation
        warnings in the browser (but still emit the Python warning).
    show_once : bool, default=False
        If True, the warning will only be shown once per unique message (based on
        message hash). Subsequent calls with the same message will be skipped.
        This is useful for warnings that may be triggered many times during a
        script run.
    """
    if show_once:
        message_hash = calc_hash(message)
        if message_hash in _shown_warnings:
            return
        _shown_warnings.add(message_hash)

    if _error_details_in_browser_enabled() and show_in_browser:
        streamlit.warning(message)

    _warn_at_caller(message)


def make_deprecated_name_warning(
    old_name: str,
    new_name: str,
    extra_message: str | None = None,
    include_st_prefix: bool = True,
) -> str:
    if include_st_prefix:
        old_name = f"st.{old_name}"
        new_name = f"st.{new_name}"

    return (
        f"`{old_name}` is deprecated and will be removed in a future release. "
        f"Use `{new_name}` instead." + (f" {extra_message}" if extra_message else "")
    )


def make_use_container_width_warning(
    use_container_width: bool, *, false_keeps_width: bool = False
) -> str:
    """Create the deprecation message for the ``use_container_width`` parameter.

    Parameters
    ----------
    use_container_width : bool
        The value passed by the user, which determines the suggested replacement.
    false_keeps_width : bool, default=False
        Whether ``use_container_width=False`` leaves ``width`` unchanged for this
        call instead of switching it to ``"content"``.
    """
    if use_container_width:
        fix = 'Use `width="stretch"` instead of `use_container_width=True`.'
    elif false_keeps_width:
        fix = "Remove `use_container_width=False`, which has no effect here."
    else:
        fix = 'Use `width="content"` instead of `use_container_width=False`.'
    return (
        "`use_container_width` is deprecated and will be removed in a future "
        f"release. {fix}"
    )


def deprecate_func_name(
    func: TFunc,
    old_name: str,
    extra_message: str | None = None,
    name_override: str | None = None,
    include_st_prefix: bool = True,
    show_in_browser: bool = True,
    show_once: bool = False,
) -> TFunc:
    """Wrap an `st` function whose name has changed.

    Wrapped functions will run as normal, but will also emit a deprecation warning
    saying that the old name will be removed in a future release.

    Parameters
    ----------
    func
        The `st.` function whose name has changed.

    old_name
        The function's deprecated name within __init__.py.

    extra_message
        An optional extra message to show in the deprecation warning.

    name_override
        An optional name to use in place of func.__name__.

    include_st_prefix
        If False, does not prefix each of the function names in the deprecation
        message with `st.*`. Defaults to True.

    show_in_browser
        Whether to show the deprecation warning in the browser. Defaults to True.
        Set to False for less intrusive deprecation warnings that only show in
        the terminal.

    show_once
        If True, the warning will only be shown once per unique message.
        Defaults to False.
    """

    @functools.wraps(func)
    def wrapped_func(*args: Any, **kwargs: Any) -> Any:
        result = func(*args, **kwargs)
        show_deprecation_warning(
            make_deprecated_name_warning(
                old_name,
                name_override
                or (str(func.__name__) if hasattr(func, "__name__") else "unknown"),
                extra_message,
                include_st_prefix=include_st_prefix,
            ),
            show_in_browser=show_in_browser,
            show_once=show_once,
        )
        return result

    # Update the wrapped func's name & docstring so st.help does the right thing
    wrapped_func.__name__ = old_name
    wrapped_func.__doc__ = func.__doc__
    return cast("TFunc", wrapped_func)


def deprecate_obj_name(
    obj: TObj,
    old_name: str,
    new_name: str,
    include_st_prefix: bool = True,
) -> TObj:
    """Wrap an `st` object whose name has changed.

    Wrapped objects will behave as normal, but will also emit a deprecation warning
    saying that the old name will be removed in a future release.

    Parameters
    ----------
    obj
        The `st.` object whose name has changed.

    old_name
        The object's deprecated name within __init__.py.

    new_name
        The object's new name within __init__.py.

    include_st_prefix
        If False, does not prefix each of the object names in the deprecation
        message with `st.*`. Defaults to True.
    """

    return _create_deprecated_obj_wrapper(
        obj,
        lambda: show_deprecation_warning(
            make_deprecated_name_warning(
                old_name, new_name, include_st_prefix=include_st_prefix
            )
        ),
    )


def _create_deprecated_obj_wrapper(obj: TObj, show_warning: Callable[[], Any]) -> TObj:
    """Create a wrapper for an object that has been deprecated. The first
    time one of the object's properties or functions is accessed, the
    given `show_warning` callback will be called.
    """
    has_shown_warning = False

    def maybe_show_warning() -> None:
        # Call `show_warning` if it hasn't already been called once.
        nonlocal has_shown_warning
        if not has_shown_warning:
            has_shown_warning = True
            show_warning()

    class Wrapper:
        def __init__(self) -> None:
            # Override all the Wrapped object's magic functions
            for name in Wrapper._get_magic_functions(obj.__class__):
                setattr(
                    self.__class__,
                    name,
                    property(self._make_magic_function_proxy(name)),
                )

        def __getattr__(self, attr: str) -> Any:
            # We handle __getattr__ separately from our other magic
            # functions. The wrapped class may not actually implement it,
            # but we still need to implement it to call all its normal
            # functions.
            if attr in self.__dict__:
                return getattr(self, attr)

            maybe_show_warning()
            return getattr(obj, attr)

        @staticmethod
        def _get_magic_functions(self_cls: type[object]) -> list[str]:
            # ignore the handful of magic functions we cannot override without
            # breaking the Wrapper.
            ignore = ("__class__", "__dict__", "__getattribute__", "__getattr__")
            return [
                name
                for name in dir(self_cls)
                if name not in ignore and name.startswith("__")
            ]

        @staticmethod
        def _make_magic_function_proxy(name: str) -> Callable[[Any], Any]:
            def proxy(_self: Any, *args: Any) -> Any:
                maybe_show_warning()
                return getattr(obj, name)

            return proxy

    return cast("TObj", Wrapper())
