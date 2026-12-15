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

import re
import types
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from streamlit import env_util
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitIncompatibleParametersError,
    StreamlitMissingRequiredParameterError,
    StreamlitPageNotFoundError,
    StreamlitValueError,
)
from streamlit.path_security import is_windows_unc_path
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx
from streamlit.source_util import page_icon_and_name
from streamlit.string_util import to_help_str, validate_icon_or_emoji
from streamlit.url_util import is_url
from streamlit.util import calc_hash


def _raise_if_unsafe_page_path(page_path: str, *, error_prefix: str = "") -> None:
    """Reject page paths that are unsafe to pass to filesystem operations."""
    if "\x00" in page_path:
        raise StreamlitAPIException(
            f"{error_prefix}Page paths must not contain null bytes.",
            error_id="page-path-contains-null-bytes",
        )

    # Reject UNC, device-namespace, and extended-prefix paths lexically: resolving
    # them can make Windows open an SMB connection and leak the server process's
    # NTLM credentials, or access a Windows device directly. Drive-absolute paths
    # (for example, "C:\app\page.py") remain allowed by the navigation API contract.
    if env_util.IS_WINDOWS and is_windows_unc_path(page_path):
        raise StreamlitAPIException(
            f"{error_prefix}Network paths and device paths are not supported. "
            "Use a path relative to the app entrypoint, or a local absolute path "
            r"such as 'C:\app\page.py'.",
            error_id="page-network-path-not-supported",
        )


def _sanitize_url_path(title: str) -> str:
    """Sanitize a title string to be used as a URL path.

    Converts the title to lowercase, replaces whitespace with underscores,
    and removes special characters that are not URL-safe.
    """
    # Convert to lowercase and normalize all whitespace to underscores.
    path = re.sub(r"\s+", "_", title.lower())
    # Remove characters that are problematic in URLs: & # ? / ' and others
    path = re.sub(r"[&#?/\\:*\"<>|']", "", path)
    # Remove leading/trailing underscores
    path = path.strip("_")
    # Replace multiple consecutive underscores with a single one
    path = re.sub(r"_+", "_", path)
    return path


def _raise_if_nested_url_path(url_path: str) -> None:
    """Reject nested URL pathnames until they are supported."""
    # Browsers would resolve static assets relative to the nested page URL,
    # so a path like foo/bar would look for assets under /foo/ instead of the app root.
    if "/" in url_path:
        raise StreamlitAPIException(
            f"The `url_path` `{url_path}` cannot include `/`. "
            "Streamlit does not support nested URL pathnames yet, so use a single "
            "path segment (e.g. `foo_bar`). To upvote support for nested pathnames, "
            "see GitHub issue [#8971](https://github.com/streamlit/streamlit/issues/8971).",
            error_id="page-nested-url-path",
        )


def _normalize_page_help(help: str | None) -> str:
    """Return ``help`` dedented, or ``""`` when it is ``None`` or only whitespace."""
    if help is None:
        return ""
    dedented = to_help_str(help)
    return dedented if dedented.strip() else ""


if TYPE_CHECKING:
    from collections.abc import Callable


class Page:
    """Configure a page for ``st.navigation`` in a multipage app.

    Call ``st.Page`` to initialize a ``Page`` object, and pass it to
    ``st.navigation`` to declare a page in your app.

    When a user navigates to a page, ``st.navigation`` returns the selected
    ``Page`` object. Call ``.run()`` on the returned ``Page``
    object to execute the page. You can only run the page returned by
    ``st.navigation``, and you can only run it once per app rerun.

    A page can be defined by a Python file, ``Callable``, or external URL.

    Parameters
    ----------
    page : str, Path, or callable
        The source for the internal or external page. This can be one of the
        following values:

        - ``callable``: Streamlit executes the callable when it runs the page.
          The ``callable`` can't accept arguments.
        - Path to a Python file: Streamlit executes the Python script when it
          runs the page. The path can be a string or ``pathlib.Path``
          object. It can be absolute or relative to the entrypoint file.
        - URL: Streamlit opens the URL in a new tab when a user selects it
          in the navigation menu or a page link. In this case, the app doesn't
          rerun. The URL must contain an HTTP or HTTPS scheme, like
          ``"https://docs.streamlit.io"``. If the page is defined by a URL,
          then the ``title`` parameter is required.

    title : str or None
        The title of the page. If this is ``None`` (default), the page title
        (in the browser tab) and label (in the navigation menu) will be
        inferred from the filename or callable name in ``page``. For more
        information, see `Overview of multipage apps
        <https://docs.streamlit.io/st.page.automatic-page-labels>`_.

        The title supports GitHub-flavored Markdown of the following types:
        Bold, Italics, Strikethrough, Inline Code, and Images. Images display
        like icons, with a max height equal to the font height.

        Unsupported Markdown elements are unwrapped so only their children
        (text contents) render. Common block-level Markdown (headings,
        lists, blockquotes) is automatically escaped and displays as
        literal text in labels.

        See the ``body`` parameter of |st.markdown|_ for additional, supported
        Markdown directives.

        .. |st.markdown| replace:: ``st.markdown``
        .. _st.markdown: https://docs.streamlit.io/develop/api-reference/text/st.markdown

    icon : str or None
        An optional emoji or icon to display next to the page title and label.
        If ``icon`` is ``None`` (default) and the page is defined by a file,
        Streamlit uses a leading emoji in the filename, if present. Otherwise,
        no icon is displayed next to the page label in the navigation menu,
        and the default Streamlit icon is displayed next to the title (in the
        browser tab). Pass ``icon=""`` to show no icon next to the page label
        and keep the default browser-tab icon, even when the filename contains
        an emoji. If ``icon`` is a non-empty string, the following options
        are valid:

        - A single-character emoji. For example, you can set ``icon="🚨"``
            or ``icon="🔥"``. Emoji short codes are not supported.

        - An icon from the Material Symbols library (rounded style) in the
            format ``":material/icon_name:"`` where "icon_name" is the name
            of the icon in snake case.

            For example, ``icon=":material/thumb_up:"`` will display the
            Thumb Up icon. Find additional icons in the `Material Symbols \
            <https://fonts.google.com/icons?icon.set=Material+Symbols&icon.style=Rounded>`_
            font library.

        - ``"spinner"``: Displays a spinner as an icon. In this case, the
          spinner only displays next to the page label in the navigation menu.
          The spinner isn't used as the page favicon next to the title in the
          browser tab. The favicon is the default Streamlit icon unless
          otherwise specified with the ``page_icon`` parameter of
          ``st.set_page_config``.

    url_path : str or None
        The page's URL pathname, which is the path relative to the app's root
        URL. If this is ``None`` (default), the URL pathname will be inferred
        from the filename or callable name in ``page``. For more information,
        see `Overview of multipage apps
        <https://docs.streamlit.io/st.page.automatic-page-urls>`_.

        Each page's URL pathname must be unique among all pages passed to
        ``st.navigation``, including pages in different sections, hidden
        pages, and external URL pages.

        The default page will have a pathname of ``""``, indicating the root
        URL of the app. If you set ``default=True``, the page is served at the
        root URL instead of ``url_path``, but its ``url_path`` or inferred
        pathname must still be unique. ``url_path`` can't include forward
        slashes because Streamlit doesn't support nested URL pathnames yet.
        To upvote support for nested pathnames, see GitHub issue
        `#8971 <https://github.com/streamlit/streamlit/issues/8971>`_.

    default : bool
        Whether this page is the default page to be shown when the app is
        loaded. If ``default`` is ``False`` (default), the page will have a
        nonempty URL pathname. However, if no default page is passed to
        ``st.navigation`` and this is the first page, this page will become the
        default page. If ``default`` is ``True``, Streamlit serves the page at
        the app's root URL, so its public pathname is ``""``. The ``url_path``
        you pass, or the inferred pathname if you omit it, must still be
        unique.

    visibility : "visible" or "hidden"
        Whether the page is shown in the navigation menu. If this is
        ``"visible"`` (default), the page appears in the navigation menu. If
        this is ``"hidden"``, the page is excluded from the navigation menu.
        Hidden pages defined by Python files or callables remain accessible
        by ``st.page_link`` and ``st.switch_page``. External URLs can always
        be accessed using ``st.page_link`` regardless of their inclusion or
        visibility in the navigation menu.

        .. note::

           Navigating to an internal page by URL starts a new session. For
           any internal page to be accessible by URL, it must be passed to
           ``st.navigation`` during the new session's initial script
           run. The page can be visible or hidden.

    help : str or None
        A short summary of the page, shown as a tooltip on the page's item in
        the navigation menu. If this is ``None`` (default), no tooltip is
        displayed.

        Write it to help users and agents find the right page without
        opening it. In one to three short sentences (about 200 characters),
        say what the page shows, what users can do there, and what sets it
        apart from similar pages. Describe the page itself, not its current
        values or step-by-step instructions.

        Streamlit shows the summary as soon as the page is passed to
        ``st.navigation``, before the page runs. It's also the default
        tooltip of ``st.page_link`` for this page. The agent API (see
        ``server.enableAgentApi``) reports it as the page's ``help`` in its
        snapshot, except for external-URL pages, which the snapshot doesn't
        list. It isn't shown on the page and doesn't set the meta
        description.

        The summary can optionally contain GitHub-flavored Markdown,
        including the Markdown directives described in the ``body``
        parameter of ``st.markdown``.

    Attributes
    ----------
    help : str
        The help text of the page, as Markdown.

        If no help was declared in ``st.Page``, this property returns ``""``.

    icon : str
        The icon of the page.

        If no icon was declared in ``st.Page``, this property returns ``""``.

    title : str
        The title of the page.

        Unless declared otherwise in ``st.Page``, the page title is inferred
        from the filename or callable name. For more information, see
        `Overview of multipage apps
        <https://docs.streamlit.io/st.page.automatic-page-labels>`_.

        The title supports GitHub-flavored Markdown as described in ``st.Page``.

    url_path : str
        The page's URL pathname, which is the path relative to the app's root
        URL.

        Unless declared otherwise in ``st.Page``, the URL pathname is inferred
        from the filename or callable name. For more information, see
        `Overview of multipage apps
        <https://docs.streamlit.io/st.page.automatic-page-urls>`_.

        The default page will always have a ``url_path`` of ``""`` to indicate
        the root URL (e.g. homepage).

    visibility : Literal["visible", "hidden"]
        Whether the page is shown in the navigation menu. If this is
        ``"visible"`` (default), the page appears in the navigation menu. If
        this is ``"hidden"``, the page is excluded from the navigation menu.

        For internal pages, hidden pages remain accessible via direct URL,
        ``st.page_link``, or ``st.switch_page``. For external URL pages,
        hidden pages are not URL-accessible or switchable via
        ``st.switch_page``; they can still be linked with ``st.page_link``.

        .. note::

           Navigating to an internal page by URL starts a new session.
           For a hidden page to be accessible by URL, it must be passed
           to ``st.navigation`` during the new session's initial script
           run.

    Example
    -------
    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        def page2():
            st.title("Second page")

        pg = st.navigation([
            st.Page(
                "page1.py",
                title="First page",
                icon="🔥",
                help=(
                    "Quarterly sales by region and product line. "
                    "Filter by region and download the table as CSV."
                ),
            ),
            st.Page(page2, title="Second page", icon=":material/favorite:"),
            st.Page(
                "https://docs.streamlit.io",
                title="Streamlit Docs",
                icon=":material/open_in_new:"
            ),
        ])
        pg.run()
    """

    _created_outside_run: bool = False

    @gather_metrics("Page", _positional_arg_offset=1)
    def __init__(
        self,
        page: str | Path | Callable[[], None],
        *,
        title: str | None = None,
        icon: str | None = None,
        url_path: str | None = None,
        default: bool = False,
        visibility: Literal["visible", "hidden"] = "visible",
        help: str | None = None,
    ) -> None:
        # Must appear before the return so all pages, even if running in bare Python,
        # have a _default property. This way we can always tell which script needs to run.
        self._default: bool = default
        self._external_url: str | None = None
        self._created_outside_run: bool = False
        # Set to True by st.navigation on the selected page.
        self._can_be_called: bool = False

        # Validate and store visibility before potential early return
        if visibility not in {"visible", "hidden"}:
            raise StreamlitValueError("visibility", ["visible", "hidden"])
        self._visibility: Literal["visible", "hidden"] = visibility
        self._help: str = _normalize_page_help(help)

        ctx = get_script_run_ctx()
        if not ctx:
            self._created_outside_run = True
            return

        # Check if page is an external URL
        if isinstance(page, str) and is_url(page):
            if title is None or title.strip() == "":
                raise StreamlitMissingRequiredParameterError(
                    "title",
                    detail=(
                        "External URL pages require a non-empty title. "
                        f"Please provide a title for the URL: {page}"
                    ),
                )
            if default:
                raise StreamlitIncompatibleParametersError(
                    "page=<external URL>",
                    "default=True",
                    explanation="External URL pages cannot be set as the default page.",
                )
            self._external_url = page
            self._page: Path | Callable[[], None] | None = None
            self._title: str = title
            self._icon: str = validate_icon_or_emoji(icon)
            # For external URLs, use a sanitized version of title as url_path if not provided
            self._url_path: str = (
                _sanitize_url_path(title) if url_path is None else url_path
            )

            # Validate url_path for external URLs (same constraints as internal pages)
            self._url_path = self._url_path.strip().strip("/")
            if self._url_path == "":
                raise StreamlitMissingRequiredParameterError(
                    "url_path",
                    detail=(
                        "Provide a non-empty `url_path`, or omit it and provide a "
                        "`title` that can be converted to a valid URL path."
                    ),
                )
            _raise_if_nested_url_path(self._url_path)

            return

        if isinstance(page, (str, Path)):
            page_path = str(page)
            _raise_if_unsafe_page_path(
                page_path, error_prefix="Unable to create Page. "
            )

        main_path = ctx.pages_manager.main_script_parent
        if isinstance(page, str):
            page = Path(page)
        if isinstance(page, Path):
            page = (main_path / page).resolve()

            if not page.is_file():
                raise StreamlitPageNotFoundError(page.name)

        inferred_name = ""
        inferred_icon = ""
        if isinstance(page, Path):
            inferred_icon, inferred_name = page_icon_and_name(page)
        elif hasattr(page, "__name__"):
            inferred_name = str(page.__name__)
        elif title is None:
            # At this point, we know the page is not a string or a path, so it
            # must be a callable. We expect it to have a __name__ attribute,
            # but in special cases (e.g. a callable class instance), one may
            # not exist. In that case, we should inform the user the title is
            # mandatory.
            raise StreamlitMissingRequiredParameterError(
                "title",
                detail="Streamlit cannot infer a title from this callable.",
            )

        self._page = page
        self._title = title or inferred_name.replace("_", " ")

        if icon is not None:
            # An explicit icon wins, including icon="", which means no icon.
            self._icon = validate_icon_or_emoji(icon)
        else:
            self._icon = validate_icon_or_emoji(inferred_icon)

        if self._title.strip() == "":
            raise StreamlitMissingRequiredParameterError(
                "title",
                detail="It cannot be empty or consist of underscores/spaces only.",
            )

        self._url_path = inferred_name
        if url_path is not None:
            url_path_trimmed = url_path.strip()
            stripped_url_path = url_path_trimmed.strip("/")
            if stripped_url_path.strip() == "" and not default:
                raise StreamlitMissingRequiredParameterError(
                    "url_path",
                    detail="It can only be empty for the default page.",
                )

            self._url_path = stripped_url_path
            _raise_if_nested_url_path(self._url_path)

    @property
    def title(self) -> str:
        """The title of the page.

        Unless declared otherwise in ``st.Page``, the page title is inferred
        from the filename or callable name. For more information, see
        `Overview of multipage apps
        <https://docs.streamlit.io/st.page.automatic-page-labels>`_.

        The title supports GitHub-flavored Markdown as described in ``st.Page``.
        """
        _raise_if_page_created_outside_run(self)
        return self._title

    @property
    def icon(self) -> str:
        """The icon of the page.

        If no icon was declared in ``st.Page``, this property returns ``""``.
        """
        _raise_if_page_created_outside_run(self)
        return self._icon

    @property
    def help(self) -> str:
        """The page's summary from ``help``, as Markdown.

        This is the tooltip on the page's item in the navigation menu and the
        default tooltip of ``st.page_link`` for this page. If no help was
        declared in ``st.Page``, this property returns ``""``.
        """
        return self._help

    @property
    def url_path(self) -> str:
        """The page's URL pathname, which is the path relative to the app's \
        root URL.

        Unless declared otherwise in ``st.Page``, the URL pathname is inferred
        from the filename or callable name. For more information, see
        `Overview of multipage apps
        <https://docs.streamlit.io/st.page.automatic-page-urls>`_.

        The default page will always have a ``url_path`` of ``""`` to indicate
        the root URL (e.g. homepage).
        """
        _raise_if_page_created_outside_run(self)
        return "" if self._default else self._url_path

    @property
    def visibility(self) -> Literal["visible", "hidden"]:
        """The visibility of the page in the navigation menu.

        This property returns ``"visible"`` (default) or ``"hidden"``.
        Hidden internal pages are not shown in the navigation menu but can
        still be accessed via URL or programmatically using ``st.switch_page``
        or ``st.page_link``. Hidden external pages can only be opened via
        ``st.page_link``.
        """
        return self._visibility

    @property
    def is_external(self) -> bool:
        """Whether this page is an external URL.

        If ``True``, clicking this page in the navigation menu will open
        the external URL in a new browser tab instead of navigating within
        the app.
        """
        _raise_if_page_created_outside_run(self, only_in_script_run=True)
        return self._external_url is not None

    @property
    def external_url(self) -> str | None:
        """The external URL of the page, if this is an external link.

        Returns ``None`` if this is not an external URL page.
        """
        _raise_if_page_created_outside_run(self, only_in_script_run=True)
        return self._external_url

    def run(self) -> None:
        """Execute the page.

        When a page is returned by ``st.navigation``, use the ``.run()`` method
        within your entrypoint file to render the page. You can only call this
        method on the page returned by ``st.navigation``. You can only call
        this method once per run of your entrypoint file.

        For external URL pages, this method does nothing as the navigation
        to the external URL is handled by the frontend.

        """
        # Keep bare-mode `st.navigation(...).run()` a no-op outside a script run
        # (st.navigation marks the returned page callable), while rejecting both
        # direct `.run()` calls and any `.run()` inside an active script run.
        _raise_if_page_created_outside_run(self, only_in_script_run=self._can_be_called)

        if not self._can_be_called:
            raise StreamlitAPIException(
                "This page cannot be called directly. Only the page returned from st.navigation can be called once.",
                error_id="page-cannot-be-called-directly",
            )

        self._can_be_called = False

        # External URL pages don't execute code - navigation is handled by frontend
        if self.is_external:
            return

        ctx = get_script_run_ctx()
        if not ctx:
            return

        with ctx.run_with_active_hash(self._script_hash):
            if isinstance(self._page, Path):
                code = ctx.pages_manager.get_page_script_byte_code(str(self._page))
                module = types.ModuleType("__main__")
                # We want __file__ to be the string path to the script
                module.__dict__["__file__"] = str(self._page)
                exec(code, module.__dict__)  # noqa: S102
                return

            if self._page is not None:
                self._page()

    @property
    def _script_hash(self) -> str:
        return calc_hash(self._url_path)


# Keep this alias for backward compatibility with existing imports and
# isinstance checks.
StreamlitPage = Page


def _raise_if_page_created_outside_run(
    page: Page, *, only_in_script_run: bool = False
) -> None:
    """Raise an error if ``page`` was instantiated outside a script run."""
    # Identity check avoids triggering on truthy MagicMock(spec=Page) instances in tests.
    if getattr(page, "_created_outside_run", False) is not True:
        return
    if only_in_script_run and get_script_run_ctx(suppress_warning=True) is None:
        return
    raise StreamlitAPIException(
        "This `st.Page` object was created outside of a Streamlit script run "
        "(for example, at module import time in an `st.App` callable app). "
        "Create `st.Page` objects inside your app entrypoint callable instead.",
        error_id="page-created-outside-script-run",
    )


def _create_page(page: str | Path, *, default: bool = False) -> Page:
    """Create an internal Page without recording public-command telemetry."""
    page_object = Page.__new__(Page)
    # ``gather_metrics`` wraps ``__init__``, so ``__wrapped__`` is the original
    # initializer; calling it directly skips the telemetry recorded for st.Page.
    Page.__init__.__wrapped__(  # type: ignore[attr-defined]  # ty: ignore[missing-attribute]
        page_object, page, default=default
    )
    return page_object


def _validate_registered_page(page: Page) -> None:
    """Validate that a ``Page`` matches what was registered with
    ``st.navigation``.

    Page hashes are derived solely from ``url_path``, so two ``Page``
    objects sharing a ``url_path`` collide even when their underlying source
    differs. Without this check, ``st.switch_page`` and ``st.page_link`` would
    silently route to the registered page rather than surfacing the mismatch.

    If no page with the same hash is registered, validation is skipped so apps
    that haven't called ``st.navigation`` are unaffected.
    """
    if page.is_external:
        return

    ctx = get_script_run_ctx()
    if not ctx:
        return

    registered = ctx.pages_manager.get_pages().get(page._script_hash)
    if registered is None:
        return

    registered_script_path = registered.get("script_path", "")
    if isinstance(page._page, Path):
        if str(page._page) != registered_script_path:
            registered_source = registered_script_path or "a callable"
            raise StreamlitAPIException(
                f"The page references `{page._page}`, but a different page is "
                f"registered with `st.navigation` for URL pathname "
                f"`/{page.url_path}` (`{registered_source}`). Pass the page "
                "object returned by `st.navigation` or re-create the page "
                "with the matching source.",
                error_id="page-source-mismatch-file",
            )
    elif callable(page._page) and registered_script_path:
        raise StreamlitAPIException(
            f"The page is a callable, but a file-based page "
            f"(`{registered_script_path}`) is registered with `st.navigation` "
            f"for URL pathname `/{page.url_path}`. Pass the page object "
            "returned by `st.navigation` or re-create the page with the "
            "matching source.",
            error_id="page-source-mismatch-callable",
        )
    # Callable-vs-callable collisions fall through intentionally: PageInfo
    # only stores an empty script_path for callables, so we have no identity
    # to compare the two functions against.
