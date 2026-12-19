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

# NOTE: snowflake.snowpark and sqlalchemy aren't always installed, so their
# imports need `type: ignore` comments, which would be reported as unused when
# the packages are available.
# mypy: no-warn-unused-ignores

"""Records database queries for the page profile's per-run query totals and
its list of Snowflake queries.

Only hooks the libraries provide are used, and the cursors, engines and
sessions an app gets are never replaced or wrapped, so some queries aren't
recorded. The page profile reports one total across these sources, and the
time of the longest timed query:

- Snowflake connector: ``SnowflakeConnection.query()``, timed around its
  ``execute`` call. The connector has no query hook, so queries the app runs
  on its own cursors aren't recorded.
- SQLAlchemy: the ``SQLConnection`` engine, through its cursor execute
  events.
- Snowpark: sessions from ``SnowflakeConnection.session()`` and the active
  session, through Snowpark's query listener (Snowpark 1.26 or later, with
  thread-safe sessions on). It's notified only after a query finishes, so
  these queries are counted but not timed.

Queries are recorded only on threads attached to a script run that gathers
usage stats. An instrumentation failure is logged at debug level and never
changes a query's result or error.

Each timed query's time also counts toward at most one overlap total:
``time_in_commands`` if it ran inside a listed command, otherwise
``time_in_cache`` if a recorded cached call was open on its thread. That lets
analysis subtract query time from command and cache times without counting it
twice.

Recorded queries with a Snowflake query ID are also listed in the run's
``SnowflakeQueryLog``: connector queries and SQLAlchemy queries through
Snowflake's dialect, failed ones included, and Snowpark queries other than its
describe queries. Each lists the app frames that led to it, so that a tool
with the app's source can find where the query came from. An app frame is in
a file under the main script's directory, outside
Streamlit and the installed packages there. Its file is identified by a hash
of its contents rather than its path.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import os
import sys
import threading
import time
import weakref
from typing import TYPE_CHECKING, Any, Final

from streamlit import config
from streamlit.logger import get_logger
from streamlit.proto.PageProfile_pb2 import SnowflakeQuery
from streamlit.runtime.scriptrunner_utils.query_run_stats import (
    SnowflakeQueryLog,
    SnowflakeQueryRecord,
)
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    RunLocation,
    ThreadState,
    get_script_run_ctx,
)

if TYPE_CHECKING:
    from collections.abc import Generator
    from types import FrameType

    from snowflake.snowpark.session import Session  # type: ignore[import]
    from sqlalchemy.engine import Engine  # type: ignore[import]

    from streamlit.runtime.scriptrunner_utils.query_run_stats import QueryTotals
    from streamlit.runtime.scriptrunner_utils.run_stats import ThreadRunStats
    from streamlit.runtime.scriptrunner_utils.script_run_context import (
        ScriptRunContext,
    )

_LOGGER: Final = get_logger(__name__)

# The attribute of a SQLAlchemy execution context that holds its query's timer.
_SQLALCHEMY_TIMER_ATTR: Final = "_streamlit_query_timer"

# The most app frames listed for one Snowflake query.
MAX_APP_FRAMES: Final = 3
# Hex characters of a file's SHA-256 digest kept in a source location.
_FILE_HASH_LENGTH: Final = 12
# Directories of installed packages, which aren't app code even inside the
# app's directory, for example in a virtual environment there.
_PACKAGE_DIR_NAMES: Final = frozenset({"site-packages", "dist-packages"})
# Streamlit's own package, whose frames are never app frames, even in an
# editable install inside the app's directory.
_STREAMLIT_DIR: Final = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
# Maps an app file's real path to its modification time, size and hash when it
# was last hashed.
_file_hashes: dict[str, tuple[int, int, str]] = {}

_install_lock = threading.Lock()
# Snowpark server connections that already have the query listener.
_watched_snowpark_connections: weakref.WeakSet[Any] = weakref.WeakSet()


class QueryTimer:
    """Times one query and adds it to the totals for the run that was current
    when it started.

    Use ``start_query()`` to create one, and call ``finish()`` once when the
    query ends, on the thread that ran it.
    """

    __slots__ = (
        "_app_dir",
        "_in_cache",
        "_in_command",
        "_snowflake_queries",
        "_start",
        "_totals",
    )

    def __init__(
        self,
        totals: QueryTotals,
        snowflake_queries: SnowflakeQueryLog,
        app_dir: str | None,
        *,
        in_command: bool,
        in_cache: bool,
    ) -> None:
        self._totals = totals
        self._snowflake_queries = snowflake_queries
        self._app_dir = app_dir
        self._in_command = in_command
        self._in_cache = in_cache
        self._start = time.perf_counter()

    def finish(self, query_id: str | None = None) -> None:
        """Add the query to the totals, and to the Snowflake queries if it has
        a ``query_id``.
        """
        elapsed = time.perf_counter() - self._start
        totals = self._totals
        totals.time += elapsed
        totals.longest_time = max(totals.longest_time, elapsed)
        if self._in_command:
            totals.time_in_commands += elapsed
        elif self._in_cache:
            totals.time_in_cache += elapsed
        totals.queries += 1
        if query_id:
            _add_snowflake_query(
                self._snowflake_queries,
                self._app_dir,
                query_id,
                in_command=self._in_command,
                in_cache=self._in_cache,
            )


@functools.lru_cache(maxsize=64)
def _app_dir(main_script_path: str) -> str | None:
    """Return the real path of the directory of the app's main script."""
    if not main_script_path:
        return None
    return os.path.dirname(os.path.realpath(main_script_path))


@functools.lru_cache(maxsize=1024)
def _app_file_path(filename: str, app_dir: str) -> str | None:
    """Return the real path of ``filename`` if it's one of the app's own files,
    or None.
    """
    path = os.path.realpath(filename)
    if not path.startswith(app_dir + os.sep) or path.startswith(
        _STREAMLIT_DIR + os.sep
    ):
        return None
    # Only directories inside the app's directory are checked, so an app that
    # is itself under site-packages still has app frames.
    relative_parts = path[len(app_dir) + 1 :].split(os.sep)
    return path if _PACKAGE_DIR_NAMES.isdisjoint(relative_parts) else None


def _file_hash(path: str) -> str | None:
    """Return the start of the SHA-256 digest of the file at ``path``, or None
    if it can't be read.
    """
    try:
        stat = os.stat(path)
        cached = _file_hashes.get(path)
        if cached is not None and cached[:2] == (stat.st_mtime_ns, stat.st_size):
            return cached[2]
        with open(path, "rb") as file:
            # A tool reproduces this hash from the app's files, so it must be
            # one fixed, standard digest.
            digest = hashlib.sha256(file.read()).hexdigest()[:_FILE_HASH_LENGTH]
    except OSError:
        return None
    _file_hashes[path] = (stat.st_mtime_ns, stat.st_size, digest)
    return digest


def _app_frames(app_dir: str) -> tuple[tuple[str, int], ...]:
    """Return (file hash, line) for the innermost ``MAX_APP_FRAMES`` frames of
    the calling thread's stack that are in the app's own files.
    """
    frames: list[tuple[str, int]] = []
    frame: FrameType | None = sys._getframe(1)
    while frame is not None and len(frames) < MAX_APP_FRAMES:
        path = _app_file_path(frame.f_code.co_filename, app_dir)
        file_hash = _file_hash(path) if path is not None else None
        if file_hash is not None:
            frames.append((file_hash, frame.f_lineno or 0))
        frame = frame.f_back
    return tuple(frames)


def _run_location() -> SnowflakeQuery.RunLocation.ValueType:
    """Return where the calling thread is in the script run.

    A widget callback is CALLBACK even when its widget is in a fragment, and a
    parallel fragment's worker is PARALLEL_FRAGMENT rather than FRAGMENT.
    """
    try:
        state = ThreadState.get()
    except RuntimeError:
        return SnowflakeQuery.MAIN_SCRIPT
    if state.run_location is RunLocation.CALLBACK:
        return SnowflakeQuery.CALLBACK
    if state.is_parallel_worker:
        return SnowflakeQuery.PARALLEL_FRAGMENT
    if state.run_location is RunLocation.FRAGMENT:
        return SnowflakeQuery.FRAGMENT
    return SnowflakeQuery.MAIN_SCRIPT


def _add_snowflake_query(
    snowflake_queries: SnowflakeQueryLog,
    app_dir: str | None,
    query_id: str,
    *,
    in_command: bool,
    in_cache: bool,
) -> None:
    """Add a query that finished on the calling thread to ``snowflake_queries``."""
    index = snowflake_queries.reserve()
    if index is None:
        return
    try:
        # The query ID is already known. A failure while finding where it ran
        # still lists it, so the reserved place isn't left empty.
        record = SnowflakeQueryRecord(
            query_id=query_id,
            run_location=_run_location(),
            in_cache=in_cache,
            in_command=in_command,
            app_frames=_app_frames(app_dir) if app_dir is not None else (),
        )
    except Exception as ex:
        _LOGGER.debug("Failed to locate a Snowflake query", exc_info=ex)
        record = SnowflakeQueryRecord(
            query_id=query_id,
            run_location=SnowflakeQuery.MAIN_SCRIPT,
            in_cache=in_cache,
            in_command=in_command,
            app_frames=(),
        )
    snowflake_queries.set(index, record)


def _valid_query_id(value: Any) -> str | None:
    """Return ``value`` if it's a non-empty query ID string, else None."""
    return value if isinstance(value, str) and value else None


def _query_overlap(thread_stats: ThreadRunStats) -> tuple[bool, bool]:
    """Return ``(in_command, in_cache)`` for a query on the calling thread.
    Timed queries call this when they start, and untimed ones when they
    finish. ``in_cache`` is True only if the query isn't in a listed command.

    A cached call's times leave out the listed commands it runs, while a
    command's time includes everything it runs, so a query inside both counts
    toward the command. A recorded call's times include everything on the
    thread while it's open: its computation, the cache's own work such as a
    ``hash_funcs`` function, and in async code, other tasks while it awaits.
    """
    try:
        in_listed_command = ThreadState.get().in_listed_command
    except RuntimeError:
        # This thread has a script run context and no ThreadState, so it is not
        # inside a listed command.
        in_listed_command = False
    if in_listed_command:
        return True, False
    return False, thread_stats.cache.is_in_call


def _recording_run_ctx() -> ScriptRunContext | None:
    """Return the calling thread's script run context, if the run gathers usage
    stats.
    """
    ctx = get_script_run_ctx(suppress_warning=True)
    if ctx is None or not ctx.gather_usage_stats:
        return None
    return ctx


def start_query() -> QueryTimer | None:
    """Start timing a query, or return None if the page profile doesn't record
    it.
    """
    ctx = _recording_run_ctx()
    if ctx is None:
        return None
    stats = ctx.shared.stats
    thread_stats = stats.current_thread_stats()
    in_command, in_cache = _query_overlap(thread_stats)
    return QueryTimer(
        thread_stats.query,
        stats.snowflake_queries,
        _app_dir(ctx.main_script_path),
        in_command=in_command,
        in_cache=in_cache,
    )


def record_untimed_query(query_id: str | None = None) -> None:
    """If the page profile records it, count a finished query whose time isn't
    known, and list it in the Snowflake queries if it has a ``query_id``.

    The query counts toward the run that is current on the calling thread when
    the query finishes, which can be a later run than the one it started in.
    """
    ctx = _recording_run_ctx()
    if ctx is None:
        return
    stats = ctx.shared.stats
    thread_stats = stats.current_thread_stats()
    thread_stats.query.queries += 1
    if query_id:
        in_command, in_cache = _query_overlap(thread_stats)
        _add_snowflake_query(
            stats.snowflake_queries,
            _app_dir(ctx.main_script_path),
            query_id,
            in_command=in_command,
            in_cache=in_cache,
        )


def _start_query_safely() -> QueryTimer | None:
    try:
        return start_query()
    except Exception as ex:
        _LOGGER.debug("Failed to start query telemetry", exc_info=ex)
        return None


def _finish_safely(timer: QueryTimer, query_id_source: Any = None) -> None:
    """Finish ``timer`` with the query ID in ``query_id_source.sfqid``, if any."""
    try:
        query_id = _valid_query_id(getattr(query_id_source, "sfqid", None))
    except Exception as ex:
        # The query still counts toward the totals, without being listed.
        _LOGGER.debug("Failed to read a query ID", exc_info=ex)
        query_id = None
    try:
        timer.finish(query_id)
    except Exception as ex:
        _LOGGER.debug("Failed to record query telemetry", exc_info=ex)


@contextlib.contextmanager
def record_query(cursor: Any = None) -> Generator[None, None, None]:
    """Time the block as one query, if the page profile records it.

    ``cursor`` is the Snowflake connector cursor that runs the query, whose
    query ID is read when the block exits. Without a ``cursor``, the query is
    counted and timed but not listed.

    Errors while recording are swallowed, and an error raised by the block
    always propagates unchanged.
    """
    timer = _start_query_safely()
    try:
        yield
    finally:
        if timer is not None:
            _finish_safely(timer, cursor)


def _gathers_usage_stats() -> bool:
    return bool(config.get_option("browser.gatherUsageStats"))


def _pop_sqlalchemy_timer(context: Any) -> QueryTimer | None:
    timer: QueryTimer | None = getattr(context, _SQLALCHEMY_TIMER_ATTR, None)
    if timer is not None:
        setattr(context, _SQLALCHEMY_TIMER_ATTR, None)
    return timer


def _before_cursor_execute(
    conn: Any,  # noqa: ARG001
    cursor: Any,  # noqa: ARG001
    statement: Any,  # noqa: ARG001
    parameters: Any,  # noqa: ARG001
    context: Any,
    executemany: Any,  # noqa: ARG001
) -> None:
    if context is None:
        return
    timer = _start_query_safely()
    if timer is None:
        return
    try:
        setattr(context, _SQLALCHEMY_TIMER_ATTR, timer)
    except Exception as ex:
        _LOGGER.debug("Failed to start query telemetry", exc_info=ex)


def _after_cursor_execute(
    conn: Any,  # noqa: ARG001
    cursor: Any,
    statement: Any,  # noqa: ARG001
    parameters: Any,  # noqa: ARG001
    context: Any,
    executemany: Any,  # noqa: ARG001
) -> None:
    try:
        timer = _pop_sqlalchemy_timer(context)
        if timer is not None:
            # Snowflake's SQLAlchemy dialect runs queries on Snowflake connector
            # cursors, which have a query ID.
            _finish_safely(timer, cursor)
    except Exception as ex:
        _LOGGER.debug("Failed to record query telemetry", exc_info=ex)


def _handle_sqlalchemy_error(exception_context: Any) -> None:
    try:
        timer = _pop_sqlalchemy_timer(exception_context.execution_context)
        if timer is not None:
            _finish_safely(timer, exception_context.original_exception)
    except Exception as ex:
        _LOGGER.debug("Failed to record query telemetry", exc_info=ex)


def install_sqlalchemy_hooks(engine: Engine) -> None:
    """Record the queries on ``engine``, if usage stats are gathered.

    The events are registered on this engine only, so engines the app creates
    itself are unaffected. Engines derived from it with ``execution_options()``
    share its events.
    """
    if not _gathers_usage_stats():
        return
    try:
        from sqlalchemy import event  # type: ignore[import]

        event.listen(engine, "before_cursor_execute", _before_cursor_execute)
        event.listen(engine, "after_cursor_execute", _after_cursor_execute)
        event.listen(engine, "handle_error", _handle_sqlalchemy_error)
    except Exception as ex:
        _LOGGER.debug("Failed to install SQLAlchemy query telemetry", exc_info=ex)


def _record_snowpark_query(query_record: Any) -> None:
    try:
        query_id = None
        # Snowpark runs describe queries itself to learn result schemas, so
        # they don't point at app code worth optimizing.
        if not getattr(query_record, "is_describe", False):
            query_id = _valid_query_id(getattr(query_record, "query_id", None))
        record_untimed_query(query_id)
    except Exception as ex:
        _LOGGER.debug("Failed to record query telemetry", exc_info=ex)


@functools.cache
def _snowpark_query_listener() -> Any:
    """Return the listener added to Snowpark sessions, or None if the installed
    Snowpark is older than 1.26.
    """
    try:
        from snowflake.snowpark.query_history import (  # type: ignore[import]
            QueryListener,
        )
    except ImportError:
        return None

    class StreamlitQueryListener(QueryListener):  # type: ignore[misc]
        """Records the queries of the Snowpark sessions it's added to."""

        # Snowpark reads these to decide which queries to report.
        include_describe = True
        include_error = True

        # Snowpark calls this without catching errors, so it accepts any
        # arguments in case a later Snowpark version passes different ones.
        def _notify(self, *args: Any, **kwargs: Any) -> None:
            _record_snowpark_query(args[0] if args else None)

    return StreamlitQueryListener()


def watch_snowpark_session(session: Session) -> None:
    """Record the queries on ``session``, if usage stats are gathered and the
    installed Snowpark supports it.
    """
    if not _gathers_usage_stats():
        return
    try:
        listener = _snowpark_query_listener()
        if listener is None:
            return
        server_connection = session._conn
        # Without thread-safe sessions, Snowpark's listener lock does nothing,
        # and other threads can already be using the session. Adding a
        # listener while one of them notifies listeners would fail its query.
        if (
            getattr(server_connection, "_thread_safe_session_enabled", False)
            is not True
        ):
            return
        with _install_lock:
            if server_connection in _watched_snowpark_connections:
                return
            server_connection.add_query_listener(listener)
            _watched_snowpark_connections.add(server_connection)
    except Exception as ex:
        _LOGGER.debug("Failed to install Snowpark query telemetry", exc_info=ex)


def _watch_active_snowpark_session() -> None:
    try:
        if _snowpark_query_listener() is None:
            return
        # Read Snowpark's in-memory session list directly instead of calling
        # the public get_active_session(), which hosting runtimes can replace.
        # Streamlit in Snowflake containers replace it with one that checks the
        # session over the network and logs in again when there are no sessions
        # or several.
        from snowflake.snowpark.session import (  # type: ignore[import]
            _get_active_session,
        )

        session = _get_active_session()
    except Exception:
        # No active session, more than one, or a Snowpark without this helper.
        return
    watch_snowpark_session(session)


def install_hooks_for_run() -> None:
    """Watch the active Snowpark session, if the app has imported Snowpark.

    Call this at the start of each script run that gathers usage stats. It
    never creates, validates or queries a session, so it adds no network round
    trips. Because it runs before the script, a session the script creates or
    first gets with Snowpark directly, rather than through
    ``SnowflakeConnection.session()``, is watched only from the next run start.
    """
    try:
        if "snowflake.snowpark" in sys.modules:
            _watch_active_snowpark_session()
    except Exception as ex:
        _LOGGER.debug("Failed to install query telemetry", exc_info=ex)
