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

import asyncio
import mimetypes
import os
import signal
import sys
import threading
from typing import TYPE_CHECKING, Any, Final, Literal

from streamlit import (
    cli_util,
    config,
    env_util,
    file_util,
    net_util,
    secrets,
    url_util,
)
from streamlit.errors import StreamlitSecretNotFoundError
from streamlit.logger import get_logger
from streamlit.watcher import report_watchdog_availability, watch_file
from streamlit.web.server import Server, server_address_is_unix_socket, server_util

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

_LOGGER: Final = get_logger(__name__)


# The maximum possible total size of a static directory.
# We agreed on these limitations for the initial release of static file sharing,
# based on security concerns from the SiS and Community Cloud teams
MAX_APP_STATIC_FOLDER_SIZE = 1 * 1024 * 1024 * 1024  # 1 GB


def _set_up_signal_handler(server: Server) -> None:
    _LOGGER.debug("Setting up signal handler")

    def signal_handler(signal_number: int, stack_frame: Any) -> None:  # noqa: ARG001
        # This handler can interrupt the event loop in the middle of a
        # buffered console write, in which case the console output triggered
        # by `Server.stop` raises "RuntimeError: reentrant call inside
        # <_io.BufferedWriter>" (mainly on Windows). Defer the stop to the
        # event loop instead of running it inline whenever possible.
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # No running event loop; the server will shut down its threads
            # and exit its loop.
            server.stop()
        else:
            loop.call_soon_threadsafe(server.stop)

    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    if sys.platform == "win32":
        signal.signal(signal.SIGBREAK, signal_handler)
    else:
        signal.signal(signal.SIGQUIT, signal_handler)


def _fix_sys_path(main_script_path: str) -> None:
    """Add the script's folder to the sys path.

    Python normally does this automatically, but since we exec the script
    ourselves we need to do it instead.
    """
    sys.path.insert(0, os.path.dirname(main_script_path))


def _get_uvloop_loop_factory() -> Callable[[], asyncio.AbstractEventLoop] | None:
    """Return uvloop's event-loop factory, or None if it cannot be used.

    ``new_event_loop`` exists on our minimum uvloop (0.15.2). We still look it
    up with ``getattr`` so an unexpected older build falls back to ``install()``.
    """
    if env_util.IS_WINDOWS:
        return None

    try:
        import uvloop
    except ModuleNotFoundError:
        return None

    factory = getattr(uvloop, "new_event_loop", None)
    return factory if callable(factory) else None


def _try_install_uvloop() -> None:
    """Install uvloop as the process event-loop policy if that API exists.

    Used when uvloop is present but too old to provide ``new_event_loop``.
    ``install()`` relies on the asyncio policy APIs, which are deprecated
    from Python 3.14 and removed in 3.16.
    """
    if env_util.IS_WINDOWS:
        return

    try:
        import uvloop
    except ModuleNotFoundError:
        return

    install = getattr(uvloop, "install", None)
    if not callable(install):
        return

    try:
        install()
        _LOGGER.debug("uvloop installed as default event loop policy.")
    except Exception:
        _LOGGER.warning(
            "Failed to install uvloop. Falling back to default loop.",
            exc_info=True,
        )


def _run_server_loop(main: Coroutine[Any, Any, None]) -> None:
    """Run ``main`` on a new event loop, using uvloop when available.

    - uvloop provides ``new_event_loop``: run on ``asyncio.Runner`` so we
      avoid the deprecated event-loop policy APIs.
    - uvloop is missing or too old: call ``uvloop.install()`` when it exists,
      then ``asyncio.run()``.
    - Creating the uvloop loop fails: skip ``install()`` and use the stdlib
      loop.
    """
    loop_factory = _get_uvloop_loop_factory()
    if loop_factory is None:
        _try_install_uvloop()
    else:
        try:
            # Create the loop before Runner.run so a factory failure can
            # fall back without wrapping the server coroutine itself.
            loop = loop_factory()
        except Exception:
            # Don't call install() here: that would retry the same uvloop
            # implementation that just failed to create a loop.
            _LOGGER.warning(
                "Failed to create uvloop event loop. Falling back to default loop.",
                exc_info=True,
            )
        else:
            _LOGGER.debug("Starting new uvloop event loop for server")
            with asyncio.Runner(loop_factory=lambda: loop) as runner:
                runner.run(main)
            return

    _LOGGER.debug("Starting new event loop for server")
    asyncio.run(main)


def _fix_sys_argv(main_script_path: str, args: list[str]) -> None:
    """sys.argv needs to exclude streamlit arguments and parameters
    and be set to what a user's script may expect.
    """
    import sys

    sys.argv = [main_script_path, *list(args)]


def _on_server_start(server: Server) -> None:
    prepare_streamlit_environment(server.main_script_path)
    _print_url(server.is_running_hello)
    _maybe_print_skills_recommendation()
    report_watchdog_availability()
    _update_global_skills_in_background()

    def maybe_open_browser() -> None:
        if config.get_option("server.headless"):
            # Don't open browser when in headless mode.
            return

        if config.is_manually_set("browser.serverAddress"):
            addr = config.get_option("browser.serverAddress")
        elif config.is_manually_set("server.address"):
            if server_address_is_unix_socket():
                # Don't open browser when server address is an unix socket
                return
            addr = server_util.get_display_address(config.get_option("server.address"))
        else:
            addr = "localhost"

        cli_util.open_browser(server_util.get_url(addr))

    # Schedule the browser to open on the main thread.
    asyncio.get_running_loop().call_soon(maybe_open_browser)


def _fix_pydeck_mapbox_api_warning() -> None:
    """Prevent PyDeck from throwing when MAPBOX_API_KEY is unset.

    PyDeck requires the environment variable to exist; an empty default is
    enough when the user has not provided a token.
    """
    os.environ.setdefault("MAPBOX_API_KEY", "")


def _initialize_mimetypes() -> None:
    """Ensure common MIME types are correctly registered.

    Some systems may have misconfigured /etc/mime.types, so we explicitly
    register the types we need for serving web assets correctly.
    """
    mimetypes.add_type("text/html", ".html")
    mimetypes.add_type("application/javascript", ".js")
    mimetypes.add_type("application/javascript", ".mjs")
    mimetypes.add_type("text/css", ".css")
    mimetypes.add_type("image/webp", ".webp")


def prepare_streamlit_environment(main_script_path: str) -> None:
    """Prepare the Streamlit environment for running an app.

    This function sets up the environment needed for Streamlit to run correctly.
    It should be called before starting the runtime, whether using the CLI
    (`streamlit run`) or an ASGI server (`uvicorn myapp:app`).

    This function:
    - Validates config environment variables and raises on invalid values
    - Ensures common MIME types are correctly registered
    - Sets the MAPBOX_API_KEY environment variable for PyDeck
    - Loads secrets from secrets.toml if it exists
    - Validates static folder configuration

    Parameters
    ----------
    main_script_path
        Path to the main Streamlit script.

    Notes
    -----
    This function is automatically called by ``streamlit run``. When using
    ``st.App`` with uvicorn directly, this is called during the ASGI lifespan
    startup phase.
    """
    # Fail startup on an invalid env var, as `streamlit run` does. Use
    # format_message() because str() of a Click error omits the option and
    # variable names.
    try:
        config._validate_env_vars()
    except Exception as exc:
        # Import click only after a failure: the ASGI lifespan of `st.App` calls
        # this function and must not need the CLI library. Config imports click
        # before it raises a Click error, so if click isn't loaded, `exc` isn't
        # a Click error and is re-raised unchanged.
        if "click" not in sys.modules:
            raise
        import click

        if not isinstance(exc, click.ClickException):
            raise
        raise RuntimeError(exc.format_message()) from None

    _initialize_mimetypes()
    _fix_pydeck_mapbox_api_warning()

    # Log a malformed or unloadable secrets file once, then continue startup.
    # Cookie middleware already called load_if_toml_exists() while building
    # the app, and that probe must not raise. XSRF and auth use the same
    # probe later. Missing files stay silent.
    try:
        secrets._parse()
    except StreamlitSecretNotFoundError as exc:
        if exc.error_id != "no-secrets-found":
            # User config error: put the parser text in the message, skip traceback.
            _LOGGER.error("Failed to load secrets: %s", exc)  # noqa: TRY400
    except Exception:
        _LOGGER.exception("Failed to load secrets.toml file")

    _maybe_print_static_folder_warning(main_script_path)


def _maybe_print_static_folder_warning(main_script_path: str) -> None:
    """Prints a warning if the static folder is misconfigured."""

    if config.get_option("server.enableStaticServing"):
        static_folder_path = file_util.get_app_static_dir(main_script_path)
        if not os.path.isdir(static_folder_path):
            cli_util.print_to_cli(
                f"WARNING: Static file serving is enabled, but no static folder found "
                f"at {static_folder_path}. To disable static file serving, "
                f"set server.enableStaticServing to false.",
                fg="yellow",
            )
        else:
            # Raise warning when static folder size is larger than 1 GB
            static_folder_size = file_util.get_directory_size(static_folder_path)

            if static_folder_size > MAX_APP_STATIC_FOLDER_SIZE:
                config.set_option("server.enableStaticServing", False)
                cli_util.print_to_cli(
                    "WARNING: Static folder size is larger than 1GB. "
                    "Static file serving has been disabled.",
                    fg="yellow",
                )


def _print_url(is_running_hello: bool) -> None:
    if config.get_option("logger.hideWelcomeMessage"):
        return

    if is_running_hello:
        title_message = "Welcome to Streamlit. Check out our demo in your browser."
    else:
        title_message = "You can now view your Streamlit app in your browser."

    named_urls: list[tuple[str, str]]
    primary_url: str | None = None

    if config.is_manually_set("browser.serverAddress"):
        primary_url = server_util.get_url(config.get_option("browser.serverAddress"))
        named_urls = [("URL", primary_url)]

    elif (
        config.is_manually_set("server.address")
        and not server_address_is_unix_socket()
        and config.get_option("server.address") not in {"0.0.0.0", "::"}  # noqa: S104
    ):
        # Non-wildcard specific address - show single URL
        primary_url = server_util.get_url(config.get_option("server.address"))
        named_urls = [("URL", primary_url)]

    elif server_address_is_unix_socket():
        named_urls = [
            ("Unix Socket", config.get_option("server.address")),
        ]

    else:
        primary_url = server_util.get_url("localhost")
        named_urls = [("Local URL", primary_url)]

        internal_ip = net_util.get_internal_ip()
        if internal_ip:
            named_urls.append(("Network URL", server_util.get_url(internal_ip)))

        if config.get_option("server.headless"):
            external_ip = net_util.get_external_ip()
            if external_ip:
                named_urls.append(("External URL", server_util.get_url(external_ip)))

    cli_util.print_to_cli("")
    cli_util.print_to_cli(f"  {title_message}", fg="blue", bold=True)
    cli_util.print_to_cli("")

    for url_name, url in named_urls:
        cli_util.print_to_cli(f"  {url_name}: ", nl=False, fg="blue")
        cli_util.print_to_cli(url, bold=True)

    cli_util.print_to_cli("")

    if config.get_option("server.enableAgentApi"):
        from streamlit.web.server.starlette import starlette_agent_routes

        # Link to the schema so users can open it to learn how to call the API.
        agent_endpoints = (
            ("Agent API", starlette_agent_routes.ROUTE_AGENT_SCHEMA),
            ("MCP Server", starlette_agent_routes.ROUTE_AGENT_MCP),
        )
        if primary_url is not None:
            agent_base = primary_url.rstrip("/")
            agent_urls = [
                (label, f"{agent_base}/{path}") for label, path in agent_endpoints
            ]
        else:
            # Unix socket servers have no HTTP origin, so print root-relative
            # paths under `server.baseUrlPath`.
            base_url_path = config.get_option("server.baseUrlPath")
            agent_urls = [
                (label, url_util.make_url_path(base_url_path, path))
                for label, path in agent_endpoints
            ]

        for label, url in agent_urls:
            cli_util.print_to_cli(f"  {label}: ", nl=False, fg="blue")
            cli_util.print_to_cli(url, bold=True)

        cli_util.print_to_cli("")

    if is_running_hello:
        cli_util.print_to_cli("  Ready to create your own Python apps super quickly?")
        cli_util.print_to_cli("  Head over to ", nl=False)
        cli_util.print_to_cli("https://docs.streamlit.io", bold=True)
        cli_util.print_to_cli("")
        cli_util.print_to_cli("  May you create awesome apps!")
        cli_util.print_to_cli("")
        cli_util.print_to_cli("")


def _maybe_print_skills_recommendation() -> None:
    """Recommend installing Streamlit agent skills when starting an app.

    The message is only shown for interactive (non-headless) sessions where the
    skills are not already installed. It points users to ``streamlit skills`` so
    AI coding assistants can build and debug their apps more effectively.
    """
    if config.get_option("server.headless"):
        # Don't advertise in headless mode (e.g. deployments, CI).
        return

    if config.get_option("logger.hideWelcomeMessage"):
        return

    from streamlit.web import skills

    if skills.are_skills_installed():
        # Skills are already installed - nothing to recommend.
        return

    skills_command = cli_util.style_for_cli("streamlit skills", fg="cyan", bold=True)
    cli_util.print_to_cli("  Help agents write better Streamlit apps?", bold=True)
    cli_util.print_to_cli(
        f"  Install the official Streamlit skills by running {skills_command} "
        "in your terminal."
    )
    cli_util.print_to_cli("")


def _update_global_skills_in_background() -> None:
    """Update outdated global Streamlit agent skills without delaying startup.

    Skipped for headless starts, such as deployments and CI. Runs the update in
    a daemon thread. Logs any failure, including failing to start the thread, at
    debug level instead of letting it reach the app.
    """

    def update() -> None:
        try:
            # Import and run the update here so hashing and writing stay off
            # the server thread.
            from streamlit.web import skills

            skills.update_global_skills()
        except Exception:
            _LOGGER.debug("Could not update global Streamlit skills", exc_info=True)

    try:
        if config.get_option("server.headless"):
            return
        threading.Thread(target=update, name="GlobalSkillsUpdate", daemon=True).start()
    except Exception:
        # The process can run out of threads; the next start tries again.
        _LOGGER.debug("Could not start the global skills update", exc_info=True)


def load_config_options(flag_options: dict[str, Any]) -> None:
    """Load config options from config.toml files, then overlay the ones set by
    flag_options.

    The "streamlit run" command supports passing Streamlit's config options
    as flags. This function reads through the config options set via flag,
    massages them, and passes them to get_config_options() so that they
    overwrite config option defaults and those loaded from config.toml files.

    Parameters
    ----------
    flag_options : dict[str, Any]
        A dict of config options where the keys are the CLI flag version of the
        config option names.
    """
    # We want to filter out two things: values that are None, and values that
    # are empty tuples. The latter is a special case that indicates that the
    # no values were provided, and the config should reset to the default
    options_from_flags = {
        name.replace("_", "."): val
        for name, val in flag_options.items()
        if val is not None and val != ()
    }

    # Force a reparse of config files (if they exist). The result is cached
    # for future calls.
    config.get_config_options(force_reparse=True, options_from_flags=options_from_flags)


def _install_config_watchers(flag_options: dict[str, Any]) -> None:
    def on_config_changed(_path: str) -> None:
        load_config_options(flag_options)

    for filename in config.get_config_files("config.toml"):
        # Watch each config file path directly, even if it doesn't exist yet.
        # This allows detecting both file creation and subsequent modifications.
        # We use the poll watcher because:
        # 1. It handles non-existent paths gracefully, including when parent
        #    directories (like ~/.streamlit/) don't exist yet. The event-based
        #    watcher requires the parent directory to exist to schedule a watch.
        # 2. Config files change rarely, so the polling overhead is negligible.
        # 3. The 200ms poll interval latency is imperceptible for config reloads.
        watch_file(
            filename, on_config_changed, watcher_type="poll", allow_nonexistent=True
        )


def _prepare_asgi_app_run_context(
    main_script_path: str,
    args: list[str],
    flag_options: dict[str, Any],
    *,
    server_mode: Literal["starlette-app", "starlette-app-direct"] = "starlette-app",
) -> None:
    """Apply process-level setup shared by st.App launch modes."""
    _fix_sys_path(main_script_path)
    _fix_sys_argv(main_script_path, args)
    _install_config_watchers(flag_options)

    config._server_mode = server_mode

    report_watchdog_availability()
    _update_global_skills_in_background()


def run_asgi_app(
    main_script_path: str,
    app_import_string: str,
    args: list[str],
    flag_options: dict[str, Any],
) -> None:
    """Run a Streamlit st.App with uvicorn.

    This function is called when `streamlit run` detects an st.App instance
    in the script. It sets up the process environment and starts uvicorn.

    The App instance handles its own Streamlit-specific setup via its lifespan
    (e.g., loading secrets, preparing runtime), while this function handles
    the process-level setup that the CLI is responsible for.

    Parameters
    ----------
    main_script_path
        Path to the main Streamlit script containing the st.App.
    app_import_string
        Import string for uvicorn (e.g., "myapp:app").
    args
        Arguments to pass to the script (sys.argv).
    flag_options
        Config options from CLI flags.
    """
    from streamlit.web.server.starlette.starlette_server import UvicornRunner

    _prepare_asgi_app_run_context(main_script_path, args, flag_options)

    # Run the ASGI app using UvicornRunner
    # UvicornRunner handles: port retry, SSL, WebSocket config, signal handling
    # The st.App's lifespan will call prepare_streamlit_environment()
    # Note: URL is printed inside UvicornRunner after port is finalized
    runner = UvicornRunner(app_import_string)
    runner.run()


def run(
    main_script_path: str,
    is_hello: bool,
    args: list[str],
    flag_options: dict[str, Any],
    *,
    stop_immediately_for_testing: bool = False,
) -> None:
    """Run a script in a separate thread and start a server for the app.

    This starts a blocking asyncio eventloop.
    """
    _fix_sys_path(main_script_path)
    _fix_sys_argv(main_script_path, args)
    _install_config_watchers(flag_options)

    # Set server mode for metrics tracking
    config._server_mode = "starlette-managed"

    # Create the server. It won't start running yet.
    server = Server(main_script_path, is_hello)

    async def run_server() -> None:
        # Start the server
        await server.start()
        _on_server_start(server)

        # Install a signal handler that will shut down the server
        # and close all our threads
        _set_up_signal_handler(server)

        # return immediately if we're testing the server start
        if stop_immediately_for_testing:
            _LOGGER.debug("Stopping server immediately for testing")
            server.stop()

        # Wait until `Server.stop` is called, either by our signal handler, or
        # by a debug websocket session.
        await server.stopped

    # Define a main function to handle the event loop logic
    async def main() -> None:
        await run_server()

    # Handle running in existing event loop vs creating new one
    running_in_event_loop = False
    try:
        # Check if we're already in an event loop
        asyncio.get_running_loop()
        running_in_event_loop = True
    except RuntimeError:
        # No running event loop - this is expected for normal CLI usage
        pass

    if running_in_event_loop:
        _LOGGER.debug("Running server in existing event loop.")
        # We're in an existing event loop.
        task = asyncio.create_task(main(), name="bootstrap.run_server")
        # Store task reference on the server to keep it alive
        # This prevents the task from being garbage collected
        server._bootstrap_task = task
    else:
        # No running event loop. This is the normal CLI case.
        _run_server_loop(main())
