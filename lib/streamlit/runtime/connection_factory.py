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
import os
import re
from datetime import timedelta
from typing import Any, Final, Literal, TypeVar, cast, overload

from streamlit import config
from streamlit.connections import (
    BaseConnection,
    SnowflakeCallersRightsConnection,
    SnowflakeConnection,
    SQLConnection,
)
from streamlit.connections.util import is_module_being_imported
from streamlit.errors import StreamlitAPIException, StreamlitValueError
from streamlit.runtime.caching import cache_resource
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.secrets import secrets_singleton

# NOTE: Adding support for a new first party connection requires:
#   1. Adding the new connection name and class to this dict.
#   2. Writing two new @overloads for connection_factory: one for a
#      first-party name alone, and one for an explicit `type`.
#      - The name-only overload must declare `type: Literal["..."] | None = None`.
#        Otherwise the type checker binds a second positional argument to
#        `max_entries` (runtime binds it to `type`) and absorbs a conflicting
#        `type=` into `**kwargs`.
#      - Declare connection-specific parameters (such as `autocommit`) as
#        keyword-only (`*`). The implementation accepts only `name`, `type`,
#        `max_entries`, and `ttl` by position; other parameters come through
#        `**kwargs`.
#   3. Updating test_get_first_party_connection_helper in connection_factory_test.py.
#   4. Adding assert_type cases in lib/tests/streamlit/typing/connection_types.py.
_FIRST_PARTY_CONNECTIONS: Final[dict[str, type[BaseConnection[Any]]]] = {
    "snowflake": SnowflakeConnection,
    "snowflake-callers-rights": SnowflakeCallersRightsConnection,
    "sql": SQLConnection,
}
_SNOWPARK_CONNECTION_TYPE: Final = "snowpark"
_SNOWPARK_CONNECTION_REMOVED_ERROR: Final = (
    "The Snowpark connection was removed in favor of the Snowflake connection. "
    'Update your app to use `st.connection("<name>", type="snowflake")` with '
    "`SnowflakeConnection` instead."
)
_MODULE_EXTRACTION_REGEX = re.compile(r"No module named \'(.+)\'")
_MODULES_TO_PYPI_PACKAGES: Final[dict[str, str]] = {
    "MySQLdb": "mysqlclient",
    "psycopg2": "psycopg2-binary",
    "sqlalchemy": "sqlalchemy",
    "snowflake": "snowflake-connector-python",
    "snowflake.connector": "snowflake-connector-python",
    "snowflake.snowpark": "snowflake-snowpark-python",
}
_USE_ENV_PREFIX: Final = "env:"
_CONNECTION_DEFAULT_TTL_KEY: Final = "runner.connectionDefaultTTL"


class _TTLNotSpecified:
    """Sentinel for an omitted ``st.connection`` ``ttl``.

    It distinguishes an omitted ``ttl`` (consult ``runner.connectionDefaultTTL``)
    from an explicit ``ttl=None`` (always means "no expiry"). The ``repr`` keeps
    ``help(st.connection)`` readable.
    """

    def __repr__(self) -> str:
        return "<unset>"


_TTL_NOT_SPECIFIED: float = cast("float", _TTLNotSpecified())

# The BaseConnection bound is parameterized to `Any` below as subclasses of
# BaseConnection are responsible for binding the type parameter of BaseConnection to a
# concrete type, but the type it gets bound to isn't important to us here.
ConnectionClass = TypeVar("ConnectionClass", bound=BaseConnection[Any])


@gather_metrics("connection")
def _create_connection(
    name: str,
    connection_class: type[ConnectionClass],
    max_entries: int | None = None,
    ttl: float | timedelta | None = None,
    **kwargs: Any,
) -> ConnectionClass:
    """Return the cached connection for these arguments, and record the call.

    The metrics are recorded even if the return value is a cached one.
    """
    return _lookup_connection(
        name, connection_class, max_entries=max_entries, ttl=ttl, **kwargs
    )


def _lookup_connection(
    name: str,
    connection_class: type[ConnectionClass],
    max_entries: int | None = None,
    ttl: float | timedelta | None = None,
    **kwargs: Any,
) -> ConnectionClass:
    """Create an instance of connection_class with the given name and kwargs.

    The weird implementation of this function with the @cache_resource annotated
    function defined internally is done to allow the user to specify ttl and
    max_entries when calling st.connection.
    """

    def __create_connection(
        name: str, connection_class: type[ConnectionClass], **kwargs: Any
    ) -> ConnectionClass:
        return connection_class(connection_name=name, **kwargs)

    if not issubclass(connection_class, BaseConnection):
        raise StreamlitAPIException(
            f"{connection_class} is not a subclass of BaseConnection!",
            error_id="connection-not-base-connection-subclass",
        )

    # Normalize to float seconds so an explicit `ttl=30`, `ttl=timedelta(seconds=30)`,
    # and the server default (always a float) share a single cache entry instead
    # of splitting into separate live connections with identical expiry.
    if isinstance(ttl, timedelta):
        ttl = ttl.total_seconds()
    elif isinstance(ttl, (int, float)) and not isinstance(ttl, bool):
        ttl = float(ttl)

    # We modify our helper function's `__qualname__` here to work around default
    # `@st.cache_resource` behavior. Otherwise, `st.connection` being called with
    # different `ttl` or `max_entries` values will reset the cache with each call.
    ttl_str = str(ttl).replace(  # Avoid adding extra `.` characters to `__qualname__`
        ".", "_"
    )
    __create_connection.__qualname__ = (
        f"{__create_connection.__qualname__}_{ttl_str}_{max_entries}"
    )

    scope = connection_class.scope()
    if scope not in {"global", "session"}:
        raise StreamlitValueError(
            "scope",
            ["'global'", "'session'"],
            detail=f"Connection class {connection_class.__name__} has scope {scope!r}.",
        )

    if issubclass(connection_class, SnowflakeCallersRightsConnection):
        # Checked on every call, not only on creation: a cached connection returned
        # while a module is being imported would be shared across sessions too.
        connection_class._raise_if_module_being_imported()

    def on_release_wrapped(connection: ConnectionClass) -> None:
        connection.close()

    cached_create_connection = cache_resource(
        max_entries=max_entries,
        show_spinner="Running `st.connection(...)`.",
        ttl=ttl,
        scope=scope,
        on_release=on_release_wrapped,
    )(__create_connection)

    return cached_create_connection(name, connection_class, **kwargs)


class _DeferredConnection:
    """A connection handle that looks up the current connection on each use.

    ``st.connection()`` returns this while a module is imported. A module keeps
    what it stores at import time for the life of the process, while the
    connection behind a name can be replaced when its ``ttl`` expires and, for
    caller's-rights connections, differs per session. Looking the connection up
    on each use gives every caller the connection ``st.connection()`` would
    return to it.

    Attributes set on the handle stay on it, so tests can patch its methods.
    """

    def __init__(
        self,
        name: str,
        connection_class: type[BaseConnection[Any]],
        max_entries: int | None,
        ttl: float | timedelta | None,
        kwargs: dict[str, Any],
    ) -> None:
        self._deferred_name = name
        self._deferred_class = connection_class
        self._deferred_max_entries = max_entries
        self._deferred_ttl = ttl
        self._deferred_kwargs = kwargs

    def _resolve(self) -> BaseConnection[Any]:
        # Not counted in metrics, so page profiles count only the app's
        # st.connection() call.
        return _lookup_connection(
            self._deferred_name,
            self._deferred_class,
            max_entries=self._deferred_max_entries,
            ttl=self._deferred_ttl,
            **self._deferred_kwargs,
        )

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_deferred_"):
            # Missing only on a copy made without __init__.
            raise AttributeError(name)
        return getattr(self._resolve(), name)

    @property  # type: ignore[misc]
    def __class__(self) -> type:  # ty: ignore[incompatible-method-override]
        """The connection's class, so ``isinstance`` checks keep working."""
        return self._deferred_class

    def prepare(self, *args: Any, **kwargs: Any) -> Any:
        """Prepare a query that looks up the connection each time it runs."""
        prepare = getattr(self._deferred_class, "prepare", None)
        if prepare is None:
            raise AttributeError(
                f"{self._deferred_class.__name__} has no attribute 'prepare'"
            )
        return prepare(self, *args, **kwargs)

    def __repr__(self) -> str:
        return f"<deferred {self._deferred_class.__name__} {self._deferred_name!r}>"

    # Python looks special methods up on the type, so __getattr__ doesn't forward
    # them. Only the context manager protocol is forwarded: defining __len__ or
    # __iter__ here would change truth tests and iterable checks for connections
    # that don't support them.
    def __enter__(self) -> Any:
        return self._resolve().__enter__()

    def __exit__(self, *args: object) -> Any:
        return self._resolve().__exit__(*args)


def _invalid_connection_default_ttl(value: Any) -> StreamlitAPIException:
    """Build the error for a bad ``runner.connectionDefaultTTL`` value."""
    return StreamlitAPIException(
        "Invalid `runner.connectionDefaultTTL` value. "
        "Use a finite, non-negative number of seconds, or leave the option unset "
        "to keep connections cached until they are cleared. "
        f"Received {value!r}.",
        error_id="connection-default-ttl-invalid",
    )


def _coerce_connection_default_ttl(value: Any) -> float:
    """Return ``value`` as a non-negative number of seconds."""
    original = value
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise _invalid_connection_default_ttl(original) from None

    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise _invalid_connection_default_ttl(original)

    return float(value)


def _configured_connection_ttl() -> float | None:
    """Return the server default ``st.connection`` TTL."""
    configured = config.get_option(_CONNECTION_DEFAULT_TTL_KEY)
    if configured is None:
        return None

    return _coerce_connection_default_ttl(configured)


def _get_first_party_connection(connection_class: str) -> type[BaseConnection[Any]]:
    if connection_class == _SNOWPARK_CONNECTION_TYPE:
        raise StreamlitAPIException(
            _SNOWPARK_CONNECTION_REMOVED_ERROR,
            error_id="snowpark-connection-removed",
        )

    if connection_class in _FIRST_PARTY_CONNECTIONS:
        return _FIRST_PARTY_CONNECTIONS[connection_class]

    raise StreamlitAPIException(
        f"Invalid connection '{connection_class}'. "
        f"Supported connection classes: {_FIRST_PARTY_CONNECTIONS}",
        error_id="invalid-first-party-connection",
    )


@overload
def connection_factory(
    name: Literal["sql"],
    type: Literal["sql"] | None = None,
    max_entries: int | None = None,
    ttl: float | timedelta | None = _TTL_NOT_SPECIFIED,
    *,
    autocommit: bool = False,
    **kwargs: Any,
) -> SQLConnection:
    pass  # pragma: no cover - typing overload


@overload
def connection_factory(
    name: str,
    type: Literal["sql"],
    max_entries: int | None = None,
    ttl: float | timedelta | None = _TTL_NOT_SPECIFIED,
    *,
    autocommit: bool = False,
    **kwargs: Any,
) -> SQLConnection:
    pass  # pragma: no cover - typing overload


@overload
def connection_factory(
    name: Literal["snowflake"],
    type: Literal["snowflake"] | None = None,
    max_entries: int | None = None,
    ttl: float | timedelta | None = _TTL_NOT_SPECIFIED,
    *,
    autocommit: bool = False,
    **kwargs: Any,
) -> SnowflakeConnection:
    pass  # pragma: no cover - typing overload


@overload
def connection_factory(
    name: str,
    type: Literal["snowflake"],
    max_entries: int | None = None,
    ttl: float | timedelta | None = _TTL_NOT_SPECIFIED,
    *,
    autocommit: bool = False,
    **kwargs: Any,
) -> SnowflakeConnection:
    pass  # pragma: no cover - typing overload


@overload
def connection_factory(
    name: Literal["snowflake-callers-rights"],
    type: Literal["snowflake-callers-rights"] | None = None,
    max_entries: int | None = None,
    ttl: float | timedelta | None = _TTL_NOT_SPECIFIED,
    *,
    autocommit: bool = False,
    **kwargs: Any,
) -> SnowflakeCallersRightsConnection:
    pass  # pragma: no cover - typing overload


@overload
def connection_factory(
    name: str,
    type: Literal["snowflake-callers-rights"],
    max_entries: int | None = None,
    ttl: float | timedelta | None = _TTL_NOT_SPECIFIED,
    *,
    autocommit: bool = False,
    **kwargs: Any,
) -> SnowflakeCallersRightsConnection:
    pass  # pragma: no cover - typing overload


@overload
def connection_factory(
    name: str,
    type: type[ConnectionClass],
    max_entries: int | None = None,
    ttl: float | timedelta | None = _TTL_NOT_SPECIFIED,
    **kwargs: Any,
) -> ConnectionClass:
    pass  # pragma: no cover - typing overload


@overload
def connection_factory(
    name: str,
    type: str | None = None,
    max_entries: int | None = None,
    ttl: float | timedelta | None = _TTL_NOT_SPECIFIED,
    **kwargs: Any,
) -> BaseConnection[Any]:
    pass  # pragma: no cover - typing overload


def connection_factory(  # type: ignore
    name,
    type=None,
    max_entries=None,
    ttl=_TTL_NOT_SPECIFIED,
    **kwargs,
):
    """Create a new connection to a data store or API, or return an existing one.

    Configuration options, credentials, and secrets for connections are
    combined from the following sources:

    - The keyword arguments passed to this command.
    - The app's ``secrets.toml`` files.
    - Any connection-specific configuration files.

    The connection returned from ``st.connection`` is internally cached with
    ``st.cache_resource``. Connection types with a scope of ``"global"`` will be shared
    between sessions.

    When ``st.connection`` is called at the top level of an imported module,
    it returns a handle that looks up the current connection each time it's
    used. A module keeps what it stores at import for the life of the
    process, so the handle keeps it valid after the connection expires or is
    replaced. For caller's-rights connections, the handle resolves each
    viewer's own connection. Other connections still connect when the module
    is imported, so configuration errors are raised there.

    Parameters
    ----------
    name : str
        The connection name used for secrets lookup in ``secrets.toml``.
        Streamlit uses secrets under ``[connections.<name>]`` for the
        connection. ``type`` will be inferred if ``name`` is one of the
        following: ``"snowflake"``, ``"snowflake-callers-rights"``, or
        ``"sql"``.

    type : str, connection class, or None
        The type of connection to create. This can be one of the following:

        - ``None`` (default): Streamlit will infer the connection type from
          ``name``. If the type is not inferable from ``name``, the type must
          be specified in ``secrets.toml`` instead.
        - ``"snowflake"``: Streamlit will initialize a connection with
          |SnowflakeConnection|_.
        - ``"snowflake-callers-rights"``: Streamlit will initialize a
          ``"snowflake"``-type connection, except the connection uses the
          current viewer's identity tokens instead of the app's connection
          configuration.
        - ``"sql"``: Streamlit will initialize a connection with
          |SQLConnection|_.
        - A string path to an importable class: This must be a dot-separated
          module path ending in the importable class. Streamlit will import the
          class and initialize a connection with it. The class must extend
          ``st.connections.BaseConnection``.
        - An imported class reference: Streamlit will initialize a connection
          with the referenced class, which must extend
          ``st.connections.BaseConnection``.

        .. Important::
           Connections of type ``"snowflake-callers-rights"`` only work when
           they run in a Snowflake Snowpark Container Services environment. If
           they are used in a local environment, they will raise exceptions.

           For local development, use an environment variable or secret to
           logically switch between a ``"snowflake"`` and
           ``"snowflake-callers-rights"`` connection depending on the runtime
           environment.

        .. |SnowflakeConnection| replace:: ``SnowflakeConnection``
        .. _SnowflakeConnection: https://docs.streamlit.io/develop/api-reference/connections/st.connections.snowflakeconnection
        .. |SQLConnection| replace:: ``SQLConnection``
        .. _SQLConnection: https://docs.streamlit.io/develop/api-reference/connections/st.connections.sqlconnection

    max_entries : int or None
        The maximum number of connections to keep in the cache.
        If this is ``None`` (default), the cache is unbounded. Otherwise, when
        a new entry is added to a full cache, the oldest cached entry is
        removed.
    ttl : float, timedelta, or None
        The maximum number of seconds to keep the connection in the cache.
        If this argument is omitted, ``runner.connectionDefaultTTL`` is used.
        That option defaults to ``None``, which keeps the connection cached
        until it is cleared. Passing ``ttl`` explicitly -- including
        ``ttl=None`` -- always uses that value instead and ignores the
        server default. The server default applies to every connection type,
        including caller's-rights connections. When a connection expires, it
        is closed and the next call opens a new one.
    **kwargs : any
        Connection-specific keyword arguments that are passed to the
        connection's ``._connect()`` method. ``**kwargs`` are typically
        combined with (and take precedence over) key-value pairs in
        ``secrets.toml``. To learn more, see the specific connection's
        documentation.

    Returns
    -------
    Subclass of BaseConnection
        An initialized connection object of the specified ``type``.

    Examples
    --------
    **Example 1: Inferred connection type**

    The easiest way to create a first-party (SQL or Snowflake) connection is to use
    its default name and define the corresponding section in your ``secrets.toml`` file.
    The following example creates a ``"sql"``-type connection.

    .. code-block:: toml
        :filename: .streamlit/secrets.toml

        [connections.sql]
        dialect = "xxx"
        host = "xxx"
        username = "xxx"
        password = "xxx"

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn = st.connection("sql")

    **Example 2: Named connections**

    Creating a connection with a custom name requires you to explicitly
    specify the type. If ``type`` is not passed as a keyword argument, it must
    be set in the appropriate section of ``secrets.toml``. The following
    example creates two ``"sql"``-type connections, each with their own
    custom name. The first defines ``type`` in the ``st.connection`` command;
    the second defines ``type`` in ``secrets.toml``.

    .. code-block:: toml
        :filename: .streamlit/secrets.toml

        [connections.first_connection]
        dialect = "xxx"
        host = "xxx"
        username = "xxx"
        password = "xxx"

        [connections.second_connection]
        type = "sql"
        dialect = "yyy"
        host = "yyy"
        username = "yyy"
        password = "yyy"

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn1 = st.connection("first_connection", type="sql")
        conn2 = st.connection("second_connection")

    **Example 3: Using a path to the connection class**

    Passing the full module path to the connection class can be useful,
    especially when working with a custom connection. Although this is not the
    typical way to create first party connections, the following example
    creates the same type of connection as one with ``type="sql"``. Note that
    ``type`` is a string path.

    .. code-block:: toml
        :filename: .streamlit/secrets.toml

        [connections.my_sql_connection]
        url = "xxx+xxx://xxx:xxx@xxx:xxx/xxx"

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn = st.connection(
            "my_sql_connection", type="streamlit.connections.SQLConnection"
        )

    **Example 4: Importing the connection class**

    You can pass the connection class directly to the ``st.connection``
    command. Doing so allows static type checking tools such as ``mypy`` to
    infer the exact return type of ``st.connection``. The following example
    creates the same connection as in Example 3.

    .. code-block:: toml
        :filename: .streamlit/secrets.toml

        [connections.my_sql_connection]
        url = "xxx+xxx://xxx:xxx@xxx:xxx/xxx"

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st
        from streamlit.connections import SQLConnection

        conn = st.connection("my_sql_connection", type=SQLConnection)

    """

    if name.startswith(_USE_ENV_PREFIX):
        envvar_name = name.removeprefix(_USE_ENV_PREFIX)
        name = os.environ[envvar_name]

    # type is a nice kwarg name for the st.connection user but is annoying to work with
    # since it conflicts with the builtin function name and thus gets syntax
    # highlighted.
    connection_class = type

    if connection_class is None:
        # The inferred-name path needs its own guard: since "snowpark" is no longer a
        # first-party connection, `st.connection("snowpark")` would otherwise fall
        # through to the secrets.toml lookup and raise a confusing "no secrets" error
        # instead of the actionable removal message.
        if name == _SNOWPARK_CONNECTION_TYPE:
            raise StreamlitAPIException(
                _SNOWPARK_CONNECTION_REMOVED_ERROR,
                error_id="snowpark-connection-removed",
            )

        if name in _FIRST_PARTY_CONNECTIONS:
            # We allow users to simply write `st.connection("sql")` instead of
            # `st.connection("sql", type="sql")`.
            connection_class = _get_first_party_connection(name)
        else:
            # The user didn't specify a type, so we try to pull it out from their
            # secrets.toml file. NOTE: we're okay with any of the dict lookups below
            # exploding with a KeyError since, if type isn't explicitly specified here,
            # it must be the case that it's defined in secrets.toml and should raise an
            # Exception otherwise.
            secrets_singleton.load_if_toml_exists()
            connection_class = secrets_singleton["connections"][name]["type"]

    if isinstance(connection_class, str):
        # We assume that a connection_class specified via string is either the fully
        # qualified name of a class (its module and exported classname) or the string
        # literal shorthand for one of our first party connections. In the former case,
        # connection_class will always contain a "." in its name.
        if "." in connection_class:
            parts = connection_class.split(".")
            classname = parts.pop()

            import importlib

            connection_module = importlib.import_module(".".join(parts))
            connection_class = getattr(connection_module, classname)
        else:
            connection_class = _get_first_party_connection(connection_class)

    # At this point, connection_class should be of type Type[ConnectionClass].
    # An omitted ttl consults the server default; an explicit ttl -- including
    # ttl=None -- always wins, so it is left untouched here.
    if ttl is _TTL_NOT_SPECIFIED:
        ttl = _configured_connection_ttl()

    try:
        if is_module_being_imported():
            if not issubclass(connection_class, SnowflakeCallersRightsConnection):
                # Connects now, so configuration errors still raise at import.
                _create_connection(
                    name, connection_class, max_entries=max_entries, ttl=ttl, **kwargs
                )
            return _DeferredConnection(name, connection_class, max_entries, ttl, kwargs)
        return _create_connection(
            name, connection_class, max_entries=max_entries, ttl=ttl, **kwargs
        )
    except ModuleNotFoundError as e:
        err_string = str(e)
        missing_module = re.search(_MODULE_EXTRACTION_REGEX, err_string)

        extra_info = "You may be missing a dependency required to use this connection."
        if missing_module:
            pypi_package = _MODULES_TO_PYPI_PACKAGES.get(missing_module.group(1))
            if pypi_package:
                extra_info = f"You need to install the '{pypi_package}' package to use this connection."

        raise ModuleNotFoundError(f"{e}. {extra_info}")
