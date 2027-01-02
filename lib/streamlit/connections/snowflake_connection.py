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

# NOTE: We won't always be able to import from snowflake.{connector, snowpark}.* so need
# the `type: ignore` comment below, but that comment will explode if `warn-unused-ignores`
# is turned on when the package is available. Unfortunately, mypy doesn't provide a good
# way to configure this at a per-line level :(
# mypy: no-warn-unused-ignores

from __future__ import annotations

import os
import sys
import threading
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from streamlit import logger
from streamlit.connections import BaseConnection, query_telemetry
from streamlit.connections.util import running_in_sis
from streamlit.errors import StreamlitAPIException
from streamlit.runtime.caching import cache_data

_LOGGER: Final = logger.get_logger(__name__)

if TYPE_CHECKING:
    from datetime import timedelta
    from types import FrameType
    from uuid import UUID

    from pandas import DataFrame
    from snowflake.connector.cursor import SnowflakeCursor  # type:ignore[import]
    from snowflake.snowpark.session import Session  # type:ignore[import]

    from snowflake.connector import (  # type:ignore[import] # isort: skip
        SnowflakeConnection as InternalSnowflakeConnection,
    )

# the ANSI-compliant SQL code for "connection was not established"
# (see docs: https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-api#id6)
SQLSTATE_CONNECTION_WAS_NOT_ESTABLISHED: Final = "08001"

# The location on disk where Snowpark Container Services will mount service connection tokens.
SNOWPARK_CONNECTION_TOKEN_FILE: Final = "/snowflake/session/token"  # noqa: S105 (not a password)

# The header where Snowpark Container Services will put per-user connection tokens.
SNOWPARK_USER_TOKEN_HEADER_NAME: Final = "Sf-Context-Current-User-Token"  # noqa: S105 (not a password)

# The minimum version of the Snowflake Connector for Python that supports the container fallback.
_MIN_CONNECTOR_VERSION_FOR_FALLBACK: Final = (3, 11)


class BaseSnowflakeConnection(BaseConnection["InternalSnowflakeConnection"]):
    """Base class for Snowflake connections.

    This base class provides the common methods and properties for Snowflake
    connections. See the docstrings for each of these methods for more
    information. The docstring for ``SnowflakeConnection`` provides an overall
    description of the Snowflake connection types.
    """

    def __init__(self, connection_name: str, **kwargs: Any) -> None:
        self._session_lock = threading.Lock()
        self._shared_session: Session | None = None
        super().__init__(connection_name, **kwargs)

    def query(
        self,
        sql: str,
        *,  # keyword-only arguments:
        ttl: float | int | timedelta | None = None,
        show_spinner: bool | str = "Running `snowflake.query(...)`.",
        params: Any = None,
        **kwargs: Any,
    ) -> DataFrame:
        """Run a read-only SQL query.

        This method implements query result caching and simple error
        handling/retries. The caching behavior is identical to that of using
        ``@st.cache_data``.

        .. note::
            Queries that are run without a specified ``ttl`` are cached
            indefinitely.

        Parameters
        ----------
        sql : str
            The read-only SQL query to execute.
        ttl : float, int, timedelta or None
            The maximum number of seconds to keep results in the cache. If this
            is ``None`` (default), cached results do not expire with time.
        show_spinner : boolean or string
            Whether to enable the spinner. When a cached query is executed, no
            spinner is displayed because the result is immediately available.
            When a new query is executed, the default is to show a spinner with
            the message "Running ``snowflake.query(...)``."

            If this is ``False``, no spinner displays while executing the
            query. If this is a string, the string will be used as the message
            for the spinner.
        params : list, tuple, dict or None
            List of parameters to pass to the Snowflake Connector for Python
            ``Cursor.execute()`` method. This connector supports binding data
            to a SQL statement using qmark bindings. For more information and
            examples, see the `Snowflake Connector for Python documentation
            <https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-example#using-qmark-or-numeric-binding>`_.
            This defaults to ``None``.

        Returns
        -------
        pandas.DataFrame
            The result of running the query, formatted as a pandas DataFrame.

        Example
        -------

        >>> import streamlit as st
        >>>
        >>> conn = st.connection("snowflake")
        >>> df = conn.query("SELECT * FROM my_table")
        >>> st.dataframe(df)

        """
        from streamlit.connections import retry_util

        @retry_util.retry(
            max_attempts=3,
            wait_seconds=1,
            # We don't have to implement retries ourself for most error types as the
            # `snowflake-connector-python` library already implements retries for
            # retryable HTTP errors.
            retry_on_exception=lambda exc: (
                hasattr(exc, "sqlstate")
                and exc.sqlstate == SQLSTATE_CONNECTION_WAS_NOT_ESTABLISHED
            ),
            after=self.reset,
        )
        # `params` must be an explicit parameter (not captured from closure) so that
        # `@st.cache_data` includes it in the cache key.
        def _query(
            # Dummy parameter to retain per-instance caching.
            instance_id: UUID,  # noqa: ARG001
            sql: str,
            params: Any = None,
        ) -> DataFrame:
            cur = self._instance.cursor()
            with query_telemetry.record_query(cur):
                cur.execute(sql, params=params, **kwargs)
            return cur.fetch_pandas_all()  # type: ignore

        # We modify our helper function's `__qualname__` here to work around default
        # `@st.cache_data` behavior. Otherwise, `.query()` being called with different
        # `ttl` values will reset the cache with each call, and the query caches won't
        # be scoped by connection.
        ttl_str = str(  # Avoid adding extra `.` characters to `__qualname__`
            ttl
        ).replace(".", "_")
        _query.__qualname__ = f"{_query.__qualname__}_{self._connection_name}_{ttl_str}"
        # Query results share the connection's scope so that results fetched with a
        # session-scoped identity are never cached where other sessions can read them.
        cached_query = cache_data(
            show_spinner=show_spinner,
            ttl=ttl,
            scope=self.scope(),
        )(_query)

        return cached_query(self._connection_instance_id, sql, params)

    def write_pandas(
        self,
        df: DataFrame,
        table_name: str,
        database: str | None = None,
        schema: str | None = None,
        chunk_size: int | None = None,
        **kwargs: Any,
    ) -> tuple[bool, int, int]:
        """Write a ``pandas.DataFrame`` to a table in a Snowflake database.

        This convenience method is a thin wrapper around
        ``snowflake.connector.pandas_tools.write_pandas()`` using the
        underlying connection. The ``conn`` parameter is passed automatically.
        For more information and additional keyword arguments, see the
        `Snowflake Connector for Python documentation
        <https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-api#write_pandas>`_.

        Parameters
        ----------
        df: pandas.DataFrame
            The ``pandas.DataFrame`` object containing the data to be copied
            into the table.
        table_name: str
            Name of the table where the data should be copied to.
        database: str
            Name of the database containing the table. By default, the function
            writes to the database that is currently in use in the session.

            .. Note::
                If you specify this parameter, you must also specify the schema
                parameter.

        schema: str
            Name of the schema containing the table. By default, the function
            writes to the table in the schema that is currently in use in the
            session.
        chunk_size: int
            Number of elements to insert at a time. By default, the function
            inserts all elements in one chunk.
        **kwargs: Any
            Additional keyword arguments for
            ``snowflake.connector.pandas_tools.write_pandas()``.

        Returns
        -------
        tuple[bool, int, int]
            A tuple containing three values:

            1. A boolean value that is ``True`` if the write was successful.
            2. An integer giving the number of chunks of data that were copied.
            3. An integer giving the number of rows that were inserted.

        Example
        -------
        The following example uses the database and schema currently in use in
        the session and copies the data into a table named "my_table."

        >>> import streamlit as st
        >>> import pandas as pd
        >>>
        >>> df = pd.DataFrame(
        ...     {"Name": ["Mary", "John", "Robert"], "Pet": ["dog", "cat", "bird"]}
        ... )
        >>> conn = st.connection("snowflake")
        >>> conn.write_pandas(df, "my_table")

        """
        from snowflake.connector.pandas_tools import write_pandas  # type:ignore[import]

        success, nchunks, nrows, _ = write_pandas(
            conn=self._instance,
            df=df,
            table_name=table_name,
            database=database,
            schema=schema,
            chunk_size=chunk_size,
            **kwargs,
        )

        return (success, nchunks, nrows)

    def cursor(self) -> SnowflakeCursor:
        """Create a new cursor object from this connection.

        Snowflake Connector cursors implement the Python Database API v2.0
        specification (PEP-249). For more information, see the
        `Snowflake Connector for Python documentation
        <https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-api#object-cursor>`_.

        Returns
        -------
        snowflake.connector.cursor.SnowflakeCursor
            A cursor object for the connection.

        Example
        -------
        The following example uses a cursor to insert multiple rows into a
        table. The ``qmark`` parameter style is specified as an optional
        keyword argument. Alternatively, the parameter style can be declared in
        your connection configuration file. For more information, see the
        `Snowflake Connector for Python documentation
        <https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-example#using-qmark-or-numeric-binding>`_.

        >>> import streamlit as st
        >>>
        >>> conn = st.connection("snowflake", "paramstyle"="qmark")
        >>> rows_to_insert = [("Mary", "dog"), ("John", "cat"), ("Robert", "bird")]
        >>> conn.cursor().executemany(
        ...     "INSERT INTO mytable (name, pet) VALUES (?, ?)", rows_to_insert
        ... )

        """
        return self._instance.cursor()

    @property
    def raw_connection(self) -> InternalSnowflakeConnection:
        """Access the underlying connection object from the Snowflake\
        Connector for Python.

        For information on how to use the Snowflake Connector for Python, see
        the `Snowflake Connector for Python documentation
        <https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-example>`_.

        Returns
        -------
        snowflake.connector.connection.SnowflakeConnection
            The connection object.

        Example
        -------
        The following example uses a cursor to submit an asynchronous query,
        saves the query ID, then periodically checks the query status through
        the connection before retrieving the results.

        >>> import streamlit as st
        >>> import time
        >>>
        >>> conn = st.connection("snowflake")
        >>> cur = conn.cursor()
        >>> cur.execute_async("SELECT * FROM my_table")
        >>> query_id = cur.sfqid
        >>> while True:
        ...     status = conn.raw_connection.get_query_status(query_id)
        ...     if conn.raw_connection.is_still_running(status):
        ...         time.sleep(1)
        ...     else:
        ...         break
        >>> cur.get_results_from_sfqid(query_id)
        >>> df = cur.fetchall()

        """
        return self._instance

    def session(self) -> Session:
        """Get the Snowpark session for this connection.

        When Snowpark's thread-safe sessions are enabled (see below), the
        connection creates one Snowpark session on the first call and returns
        that same session from later calls, including calls from other threads.
        All users of the app share a standard connection and its session. A
        caller's rights connection and its session belong to one user, so
        Streamlit keeps that session out of Snowpark's ``get_active_session()``.
        Pass it explicitly to Snowpark APIs that otherwise use the active
        session, such as the ``session`` parameter of ``@udf``. After
        ``conn.reset()``, the next call creates a new session.
        In Streamlit in Snowflake on warehouses, this returns the app's active
        session instead.

        Call ``conn.session()`` wherever you need a session instead of storing
        the session yourself, for example in ``st.session_state``. Don't close
        the session: closing it also closes the connection for everyone using
        it.

        Because the session is shared by everyone using the connection,
        session-level settings such as ``session.query_tag``, ``session.conf``,
        ``session.add_import()``, and ``session.add_packages()`` apply to
        everyone, and ``session.query_history()`` records everyone's queries.
        Prefer per-call options where they exist, such as
        ``statement_params`` on DataFrame actions or ``imports`` and
        ``packages`` in ``session.udf.register()``. If you need a session of
        your own on a standard connection, create one with
        ``Session.builder.configs({"connection": conn.raw_connection}).create()``
        once rather than on every rerun, and create it again after
        ``conn.reset()``. It uses the same connection, so don't close it either.
        On a caller's rights connection, use per-call options instead: a
        session created this way stays registered with Snowpark, where other
        users' ``get_active_session()`` calls can get it.

        Reusing the session requires Snowpark's thread-safe sessions, which are
        available in ``snowflake-snowpark-python`` 1.24.0 and later and enabled
        by the ``PYTHON_SNOWPARK_ENABLE_THREAD_SAFE_SESSION`` parameter (on by
        default). Without them, every call creates a new session.

        For information on how to use Snowpark sessions, see the
        `Snowpark developer guide
        <https://docs.snowflake.com/en/developer-guide/snowpark/python/working-with-dataframes>`_
        and `Snowpark API Reference
        <https://docs.snowflake.com/en/developer-guide/snowpark/reference/python/latest/snowpark/session>`_.

        Returns
        -------
        snowflake.snowpark.Session
            The Snowpark session for this connection.

        Example
        -------
        The following example gets the Snowpark session and uses it to run a
        query.

        >>> import streamlit as st
        >>>
        >>> conn = st.connection("snowflake")
        >>> session = conn.session()
        >>> df = session.sql("SELECT * FROM my_table").collect()

        """
        from snowflake.snowpark.context import get_active_session  # type:ignore[import]
        from snowflake.snowpark.session import Session  # type:ignore[import]

        if running_in_sis():
            session = get_active_session()
            query_telemetry.watch_snowpark_session(session)
            return session

        # Look up ``self._instance`` inside the lock so concurrent callers after a
        # reset share one new connection and session.
        with self._session_lock:
            connection = self._instance
            shared_session = self._shared_session
            # Reuse the shared session only if it's on the current connection;
            # reset() or a reconnect replaces the connection.
            if shared_session is not None and shared_session.connection is connection:
                if not connection.is_closed():
                    # Watch on every call: usage stats can be turned on after the
                    # session was created, and the watcher skips connections it
                    # already watches.
                    query_telemetry.watch_snowpark_session(shared_session)
                    return shared_session
                # Reset and reconnect before building a new session: the connection
                # was closed (for example by ``with conn.session()``, which closes
                # both the shared session and its connection).
                self.reset()
                connection = self._instance

            builder = Session.builder.configs({"connection": connection})
            if self.scope() == "session":
                from snowflake.snowpark.session import (  # type:ignore[import]
                    _remove_session,
                    _session_management_lock,
                )

                # Unregister a viewer-bound session so other viewers can't get it
                # from process-wide lookups such as get_active_session(), which
                # return the only registered session without checking who owns it.
                # Holding Snowpark's registry lock (reentrant) makes those lookups
                # wait until the new session is unregistered.
                with _session_management_lock:
                    session = cast("Session", builder.create())
                    _remove_session(session)
            else:
                session = cast("Session", builder.create())
            query_telemetry.watch_snowpark_session(session)
            # Share the session only in Snowpark's thread-safe mode. Otherwise,
            # threads sharing it also share one cursor and can read each other's
            # results.
            if getattr(session._conn, "_thread_safe_session_enabled", False) is True:
                self._shared_session = session
            return session

    def close(self) -> None:
        """Closes the underlying Snowflake connection and its shared Snowpark session."""
        # Hold the lock throughout so a concurrent session() call can't build a
        # session on the connection that's being closed.
        with self._session_lock:
            shared_session, self._shared_session = self._shared_session, None
            connection, self._raw_instance = self._raw_instance, None
            try:
                # Close the connector first: it leaves running async queries alone,
                # while Session.close() on an open connector cancels all queries.
                if connection is not None:
                    connection.close()
            finally:
                # Closing the shared session unregisters it from Snowpark, which
                # otherwise keeps it until the process exits. Skip a session left
                # behind by reset(): other threads may still be using it.
                if (
                    shared_session is not None
                    and shared_session.connection is connection
                ):
                    try:
                        shared_session.close()
                    except Exception as ex:
                        _LOGGER.debug(
                            "Failed to close the Snowpark session", exc_info=ex
                        )


class SnowflakeConnection(BaseSnowflakeConnection):
    """A connection to Snowflake using the Snowflake Connector for Python.

    For standard connections, create an instance of this using
    ``st.connection("snowflake")`` or
    ``st.connection("<name>", type="snowflake")``. Connection parameters for a
    SnowflakeConnection can be specified using ``secrets.toml`` and/or
    ``**kwargs``. Connection parameters are passed to
    |snowflake.connector.connect()|_.

    When an app is running in Streamlit in Snowflake,
    ``st.connection("snowflake")`` connects automatically using the app owner's
    role without further configuration. ``**kwargs`` are ignored in this
    case. Use ``secrets.toml`` and ``**kwargs`` to configure your connection
    for local development.

    When an app is running in Snowpark Container Services or on Snowflake serverless
    compute (``compute_resource: SERVERLESS``) and has caller's rights enabled,
    ``st.connection("snowflake-callers-rights")`` connects automatically
    using the current user's identity tokens. This is a session-scoped connection
    to ensure that the identity stays tied to the active user. A caller's rights
    connection can only be used by the session that created it, and its
    ``.query()`` results are cached per session. It always uses the Snowpark
    Container Services connection settings and applies other ``**kwargs`` on top
    of them. A ``"snowflake"`` connection does this only in the container
    fallback described in Example 7.

    The Snowflake connection includes several convenience methods. For example, you
    can directly execute a SQL query with ``.query()`` or access the underlying
    Snowflake Connector object with ``.raw_connection``.

    .. |snowflake.connector.connect()| replace:: ``snowflake.connector.connect()``
    .. _snowflake.connector.connect(): https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-api#label-snowflake-connector-methods-connect

    .. Important::
        - `snowflake-snowpark-python <https://pypi.org/project/snowflake-snowpark-python/>`_
          must be installed in your environment to use this connection. You can
          install it as an extra with Streamlit:

          .. code-block:: shell

             pip install streamlit[snowflake]

        - Account identifiers must be of the form ``<orgname>-<account_name>``
          where ``<orgname>`` is the name of your Snowflake organization and
          ``<account_name>`` is the unique name of your account within your
          organization. This is dash-separated, not dot-separated like when used
          in SQL queries. For more information, see `Account identifiers
          <https://docs.snowflake.com/en/user-guide/admin-account-identifier>`_.

        - Caller's rights connections rely on credentials provided when a user first
          connects to a Streamlit app. These credentials are only valid for about
          two minutes. Therefore, caller's rights connections must be created at
          the top of an app or else the connection may fail.

        - A caller's rights connection carries the identity of the user whose
          session created it. Call ``st.connection("snowflake-callers-rights")``
          inside your app script or inside the functions that use it. Python
          imports a module once per process, so a connection created at the top
          level of an imported module would make every user run queries as the
          first user, and ``QUERY_HISTORY`` would attribute those queries to that
          user. Streamlit raises an error when a caller's rights connection is
          requested while a module is being imported, and when a session uses a
          connection that another session created. Don't store the connection,
          its ``.cursor()``, its ``.raw_connection``, or its ``.session()`` in a
          global variable or a global ``st.cache_resource`` function; objects
          taken from the connection aren't checked.

        - To develop locally with a caller's rights connection, use an
          environment variable to logically switch between a ``"snowflake"``
          connection locally and a ``"snowflake-callers-rights"`` connection in
          Snowpark Container Services.

    Examples
    --------
    **Example 1: Configuration with Streamlit secrets**

    You can configure your Snowflake connection using Streamlit's
    `Secrets management <https://docs.streamlit.io/develop/concepts/connections/secrets-management>`_.
    For example, if you have MFA enabled on your account, you can connect using
    `key-pair authentication <https://docs.snowflake.com/en/user-guide/key-pair-auth>`_.

    .. code-block:: toml
        :filename: .streamlit/secrets.toml

        [connections.snowflake]
        account = "xxx-xxx"
        user = "xxx"
        private_key_file = "/xxx/xxx/xxx.p8"
        role = "xxx"
        warehouse = "xxx"
        database = "xxx"
        schema = "xxx"

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn = st.connection("snowflake")
        df = conn.query("SELECT * FROM my_table")

    **Example 2: Configuration with keyword arguments and external authentication**

    You can configure your Snowflake connection with keyword arguments. The
    keyword arguments are merged with (and take precedence over) the values in
    ``secrets.toml``. However, if you name your connection ``"snowflake"`` and
    don't have a ``[connections.snowflake]`` dictionary in your
    ``secrets.toml`` file, Streamlit will ignore any keyword arguments and use
    the default Snowflake connection as described in Example 5 and Example 6.
    The Snowpark Container Services fallback described in Example 7 is the
    exception: it applies keyword arguments.
    To configure your connection using only keyword arguments, declare a name
    for the connection other than ``"snowflake"``.

    For example, if your Snowflake account supports SSO, you can set up a quick
    local connection for development using `browser-based SSO
    <https://docs.snowflake.com/en/user-guide/admin-security-fed-auth-use#how-browser-based-sso-works>`_.
    Because there is nothing configured in ``secrets.toml``, the name is an
    empty string and the type is set to ``"snowflake"``. This prevents
    Streamlit from ignoring the keyword arguments and using a default
    Snowflake connection.

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn = st.connection(
            "",
            type="snowflake",
            account="xxx-xxx",
            user="xxx",
            authenticator="externalbrowser",
        )
        df = conn.query("SELECT * FROM my_table")

    **Example 3: Named connection with Snowflake's connection configuration file**

    Snowflake's Python Connector supports a `connection configuration file
    <https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-connect#connecting-using-the-connections-toml-file>`_,
    which is well integrated with Streamlit's ``SnowflakeConnection``. If you
    already have one or more connections configured, you can pass the name of
    the connection to use. When you use a custom name with no
    ``[connections.<name>]`` Streamlit secrets and no connection keyword
    arguments, Streamlit passes the name to Snowflake's Python Connector as
    ``connection_name``.

    .. code-block:: toml
        :filename: ~/.snowflake/connections.toml

        [my_connection]
        account = "xxx-xxx"
        user = "xxx"
        password = "xxx"
        warehouse = "xxx"
        database = "xxx"
        schema = "xxx"

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn = st.connection("my_connection", type="snowflake")
        df = conn.query("SELECT * FROM my_table")

    Snowflake's CLI uses ``[connections.my_connection]`` sections in
    ``config.toml``. The shared ``connections.toml`` file used by the Python
    Connector omits the ``connections.`` prefix, as shown above.

    **Example 4: Named connection with Streamlit secrets and Snowflake's connection configuration file**

    If you have a Snowflake configuration file with a connection named
    ``my_connection`` as in Example 3, you can pass the connection name through
    ``secrets.toml``.

    .. code-block:: toml
        :filename: .streamlit/secrets.toml

        [connections.snowflake]
        connection_name = "my_connection"

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn = st.connection("snowflake")
        df = conn.query("SELECT * FROM my_table")

    **Example 5: Default connection with an environment variable**

    If you don't have a ``[connections.snowflake]`` dictionary in your
    ``secrets.toml`` file and use ``st.connection("snowflake")``, Streamlit
    will use the default connection for the `Snowflake Python Connector
    <https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-connect#setting-a-default-connection>`_.

    If you have a Snowflake configuration file with a connection named
    ``my_connection`` as in Example 3, you can set an environment variable to
    declare it as the default Snowflake connection.

    .. code-block:: shell

        export SNOWFLAKE_DEFAULT_CONNECTION_NAME="my_connection"

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn = st.connection("snowflake")
        df = conn.query("SELECT * FROM my_table")

    **Example 6: Default connection in Snowflake's connection configuration file**

    If you have a Snowflake configuration file that defines your ``default``
    connection, Streamlit will automatically use it if no other connection is
    declared.

    .. code-block:: toml
        :filename: ~/.snowflake/connections.toml

        [default]
        account = "xxx-xxx"
        user = "xxx"
        password = "xxx"
        warehouse = "xxx"
        database = "xxx"
        schema = "xxx"

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn = st.connection("snowflake")
        df = conn.query("SELECT * FROM my_table")

    **Example 7: Service connection in Snowpark Container Services**

    When your app runs in Snowpark Container Services and has no
    ``[connections.snowflake]`` section in ``secrets.toml`` and no Snowflake
    connector configuration (``connections.toml``, ``config.toml``, or
    ``SNOWFLAKE_CONNECTIONS``), ``st.connection("snowflake")`` connects as the
    service. It uses the ``SNOWFLAKE_ACCOUNT`` and
    ``SNOWFLAKE_HOST`` environment variables, the service token at
    ``/snowflake/session/token``, and ``SNOWFLAKE_DATABASE``,
    ``SNOWFLAKE_SCHEMA``, ``SNOWFLAKE_PROTOCOL``, and ``SNOWFLAKE_PORT`` when
    they are set. Keyword arguments passed to ``st.connection`` override these
    values.

    In this case, Streamlit authenticates by setting ``token_file_path`` to the
    service token file. The connector prefers ``token_file_path`` over ``token``,
    so passing ``token`` has no effect and Streamlit logs a warning. To use a
    different token, pass ``token_file_path`` with the path to a file that contains
    it. This replaces the default path.

    This requires ``snowflake-connector-python`` 3.11.0 or later. With an older
    connector, Streamlit skips this fallback and uses the connector's default
    connection.

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn = st.connection("snowflake")
        df = conn.query("SELECT * FROM my_table")

    This connection uses the service's identity, not the caller's. For the
    caller's identity, use ``"snowflake-callers-rights"`` as described in the
    next example.

    **Example 8: Caller's rights connection when running in Snowpark Container Services**

    You can use ``"snowflake-callers-rights"`` type connections in any
    environment running on Snowpark Container Services, including Streamlit in
    Snowflake on containers and any self-managed caller's rights Service. They
    also work on Snowflake serverless compute (``compute_resource: SERVERLESS``).

    This will use the Snowpark-provided account and host to connect. If the
    container sets a database, schema, protocol, or port, the connection uses
    them too. Without a database and schema, the session has no default
    namespace, so queries must use fully qualified table names.
    Additionally, it will set ``client_session_keep_alive`` to ``True``. These
    values may be overridden with ``**kwargs`` in ``st.connection``. For a
    complete list of keyword arguments, see the documentation for
    |snowflake.connector.connect()|_.

    .. |snowflake.connector.connect()| replace:: ``snowflake.connector.connect()``
    .. _snowflake.connector.connect(): https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-api#label-snowflake-connector-methods-connect

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn = st.connection("snowflake-callers-rights")
        df = conn.query("SELECT * FROM my_table")

    If you want to develop locally with a caller's rights connection, use an
    environment variable to logically switch between a ``"snowflake"``
    connection locally and a ``"snowflake-callers-rights"`` connection in
    Snowpark Container Services.

    .. code-block:: python
        :filename: streamlit_app.py

        import streamlit as st

        conn = (
            st.connection("snowflake")
            if "LOCAL_DEVELOPMENT" in st.secrets and st.secrets["LOCAL_DEVELOPMENT"]
            else st.connection("snowflake-callers-rights")
        )
        df = conn.query("SELECT * FROM my_table")
    """

    def _connect(self, **kwargs: Any) -> InternalSnowflakeConnection:
        import snowflake.connector  # type:ignore[import]
        from snowflake.connector import Error as SnowflakeError  # type:ignore[import]

        # If we're running in SiS-on-warehouses, just call get_active_session() and
        # retrieve the lower-level connection from it.
        if running_in_sis():
            from snowflake.snowpark.context import (  # type:ignore[import]  # isort: skip
                get_active_session,
            )

            session = get_active_session()
            query_telemetry.watch_snowpark_session(session)

            if hasattr(session, "connection"):
                return session.connection
            # session.connection is only a valid attr in more recent versions of
            # snowflake-connector-python, so we fall back to grabbing
            # session._conn._conn if `.connection` is unavailable.
            return session._conn._conn

        # We require qmark-style parameters everywhere for consistency across different
        # environments where SnowflakeConnections may be used.
        snowflake.connector.paramstyle = "qmark"

        # Otherwise, attempt to create a new connection from whatever credentials we
        # have available.
        st_secrets = self._secrets.to_dict()
        # Set when the container fallback runs. Its connector errors are real
        # connection errors, so they must not be reported as a missing configuration.
        used_container_env = False

        try:
            if len(st_secrets):
                _LOGGER.info(
                    "Connecting to Snowflake using the Streamlit secret defined under "
                    "[connections.snowflake]."
                )
                conn_kwargs = {**st_secrets, **kwargs}
                return snowflake.connector.connect(**conn_kwargs)

            # Use the default configuration as defined in https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-connect#setting-a-default-connection
            if self._connection_name == "snowflake":
                if _should_use_container_env_fallback():
                    _LOGGER.info(
                        "No connector config file found. Connecting to Snowflake using the "
                        "SNOWFLAKE_* environment variables and the service token file."
                    )
                    container_params = {
                        **_get_container_connection_params(),
                        "token_file_path": SNOWPARK_CONNECTION_TOKEN_FILE,
                        **kwargs,
                    }
                    # The token file path is always set, so a `token` here came from kwargs.
                    if "token" in container_params:
                        _LOGGER.warning(
                            "Both `token` and `token_file_path` are set for the Snowflake "
                            "connection. The Snowflake connector uses the contents of the "
                            "token file and ignores `token`. To use a different token, pass "
                            "`token_file_path` pointing to a file that contains the token instead."
                        )
                    used_container_env = True
                    return snowflake.connector.connect(**container_params)

                _LOGGER.info(
                    "Connecting to Snowflake using the default configuration as defined "
                    "in https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-connect#setting-a-default-connection"
                )
                return snowflake.connector.connect()

            # Use a named connection defined in the Snowflake connections.toml file.
            if self._connection_name and not kwargs:
                _LOGGER.info(
                    "Connecting to Snowflake using connection_name=%s.",
                    self._connection_name,
                )
                return snowflake.connector.connect(
                    connection_name=self._connection_name
                )

            return snowflake.connector.connect(**kwargs)
        except SnowflakeError:
            if not len(st_secrets) and not kwargs and not used_container_env:
                raise StreamlitAPIException(
                    "Missing Snowflake connection configuration. "
                    "Did you forget to set this in `secrets.toml`, a Snowflake configuration file, "
                    "or as kwargs to `st.connection`? "
                    "See the [SnowflakeConnection configuration documentation]"
                    "(https://docs.streamlit.io/st.connections.snowflakeconnection-configuration) "
                    "for more details and examples.",
                    error_id="snowflake-missing-connection-config",
                )
            raise


def _get_container_connection_params() -> dict[str, str | bool]:
    """Return OAuth connection params derived from the container's ``SNOWFLAKE_*`` env vars.

    The result has no credentials; callers add ``token`` or ``token_file_path``.

    Raises
    ------
        StreamlitAPIException: if ``SNOWFLAKE_ACCOUNT`` or ``SNOWFLAKE_HOST``
        is unset.
    """
    # See Snowflake docs:
    # https://docs.snowflake.com/en/developer-guide/snowpark-container-services/additional-considerations-services-jobs#configuring-caller-s-rights-for-your-service

    # Base parameters, common to all connections.
    params: dict[str, str | bool] = {
        "authenticator": "oauth",
        # OCSP checks do not work in Snowflake containers.
        "ocsp_fail_open": True,
        # Keep the session alive, because the short-lived token it was opened with
        # can't be used to reopen it once it expires.
        "client_session_keep_alive": True,
    }
    for param_name, env_var_name in (
        ("account", "SNOWFLAKE_ACCOUNT"),
        ("host", "SNOWFLAKE_HOST"),
    ):
        value = os.getenv(env_var_name)
        if value is None:
            raise StreamlitAPIException(
                f"Environment variable `{env_var_name}` not found. Is this app "
                "running in a Snowflake container environment?",
                error_id="snowflake-env-var-not-found",
            )
        params[param_name] = value

    # Forward these only when the container sets them. When the container mounts a
    # default connection file, the "snowflake" connection reads them from that file instead.
    # - Database and schema: some containers do not mount them. The session then
    #   has no default namespace, so queries need fully qualified names.
    # - Protocol and port: some containers route the connector through a local
    #   proxy (for example, http and 8082). Otherwise the connector uses https
    #   on port 443.
    for param_name, env_var_name in (
        ("database", "SNOWFLAKE_DATABASE"),
        ("schema", "SNOWFLAKE_SCHEMA"),
        ("protocol", "SNOWFLAKE_PROTOCOL"),
        ("port", "SNOWFLAKE_PORT"),
    ):
        value = os.getenv(env_var_name)
        if value is not None:
            params[param_name] = value

    return params


def _should_use_container_env_fallback() -> bool:
    """Return whether to build the default connection from the container environment.

    Connector config files and ``SNOWFLAKE_CONNECTIONS`` take precedence over the
    fallback, so a configured user or role is never silently replaced.
    """
    # Check the container environment first, so the skip reasons below are logged
    # only inside a container, where the fallback could apply.
    if not _can_connect_from_container_env():
        return False
    if os.getenv("SNOWFLAKE_CONNECTIONS"):
        _LOGGER.info(
            "Not using the container environment for the Snowflake connection "
            "because the SNOWFLAKE_CONNECTIONS environment variable is set."
        )
        return False
    try:
        from snowflake.connector.constants import (  # type:ignore[import]
            CONFIG_FILE,
            CONNECTIONS_FILE,
        )
        from snowflake.connector.version import VERSION  # type:ignore[import]
    except ImportError:
        # A connector without these keeps the default connection path.
        return False
    # The fallback passes token_file_path, which the connector supports from 3.11.0.
    if tuple(VERSION[:2]) < _MIN_CONNECTOR_VERSION_FOR_FALLBACK:
        _LOGGER.info(
            "Not using the container environment for the Snowflake connection "
            "because snowflake-connector-python %s.%s.0 or later is required.",
            *_MIN_CONNECTOR_VERSION_FOR_FALLBACK,
        )
        return False
    # A file or parent directory that can't be read counts as absent, so the fallback
    # is used. The connector couldn't use that configuration either.
    if os.path.exists(CONNECTIONS_FILE) or os.path.exists(CONFIG_FILE):
        _LOGGER.info(
            "Not using the container environment for the Snowflake connection "
            "because a Snowflake connector configuration file exists."
        )
        return False
    return True


def _can_connect_from_container_env() -> bool:
    """Return whether the container env vars and service token file are all present.

    An empty environment variable counts as unset.
    """
    return (
        bool(os.getenv("SNOWFLAKE_ACCOUNT"))
        and bool(os.getenv("SNOWFLAKE_HOST"))
        and os.path.exists(SNOWPARK_CONNECTION_TOKEN_FILE)
    )


# Module names of Python's import machinery, frozen or not.
_IMPORT_MACHINERY_MODULES: Final = frozenset(
    {
        "_frozen_importlib",
        "_frozen_importlib_external",
        "importlib._bootstrap",
        "importlib._bootstrap_external",
    }
)


def _is_module_being_imported() -> bool:
    """Returns whether the current call happens while a Python module is imported.

    Streamlit runs app scripts and pages with ``exec``, so this is only ``True`` for
    code that runs at the top level of an imported module, including a module that a
    function imports lazily.
    """
    frame: FrameType | None = sys._getframe(1)
    while frame is not None:
        if frame.f_globals.get("__name__") in _IMPORT_MACHINERY_MODULES:
            return True
        frame = frame.f_back
    return False


class SnowflakeCallersRightsConnection(SnowflakeConnection):
    """A caller's rights connection to Snowflake using the Snowflake Connector for Python.

    This will only work when running on Snowpark Container Services, Snowflake
    serverless compute, or another compatible platform.

    See ``BaseSnowflakeConnection`` for complete docs.
    """

    def __init__(self, connection_name: str, **kwargs: Any) -> None:
        self._raise_if_module_being_imported()
        # The owning session must be recorded before the base class opens the first
        # connection with that session's user token.
        self._owner_session_id = self._get_current_session_id()
        super().__init__(connection_name, **kwargs)

    @staticmethod
    def _raise_if_module_being_imported() -> None:
        """Raises if a caller's rights connection is requested during a module import.

        Python imports a module once per process, so anything a module stores at
        import time, such as this connection or a cursor taken from it, would be
        shared by every later session with the identity of the first user.
        ``st.connection`` calls this before its cache lookup, because a cached
        connection returned during an import would be shared the same way.
        """
        if _is_module_being_imported():
            raise StreamlitAPIException(
                "Caller's rights connections can't be requested while a module is "
                "being imported, because every user would then share the first "
                'user\'s identity. Call `st.connection("snowflake-callers-rights")` '
                "inside the functions that use it or in your app script.",
                error_id="snowflake-callers-rights-during-import",
            )

    @staticmethod
    def _get_current_session_id() -> str:
        """Returns the ID of the session running on the current thread.

        Raises
        ------
            StreamlitAPIException: if this is called outside of a session context.
        """
        # Local import needed to avoid cycles.
        from streamlit.runtime.scriptrunner_utils.script_run_context import (
            get_script_run_ctx,
        )

        ctx = get_script_run_ctx(suppress_warning=True)
        if ctx is None:
            raise StreamlitAPIException(
                "Caller's rights connections can only be created and used in an app "
                "execution thread. To use one from a thread you started, attach the "
                "session's context with "
                "`streamlit.runtime.scriptrunner.add_script_run_ctx`.",
                error_id="snowflake-callers-rights-outside-session",
            )
        return ctx.session_id

    def _verify_owner_session(self) -> None:
        """Raises if the current session is not the one that created this connection.

        A caller's rights connection carries the identity of the user whose session
        created it, so any other session using it would act as that user.
        """
        if self._get_current_session_id() != self._owner_session_id:
            raise StreamlitAPIException(
                "This caller's rights connection belongs to a different session and "
                "can't be shared. Call `st.connection` inside the functions that use "
                "it instead of storing the connection in a module-level variable "
                "or a global `st.cache_resource` function.",
                error_id="snowflake-callers-rights-shared-across-sessions",
            )

    @property
    def _instance(self) -> InternalSnowflakeConnection:
        self._verify_owner_session()
        return super()._instance

    def query(
        self,
        sql: str,
        *,  # keyword-only arguments:
        ttl: float | int | timedelta | None = None,
        show_spinner: bool | str = "Running `snowflake.query(...)`.",
        params: Any = None,
        **kwargs: Any,
    ) -> DataFrame:
        # Cached results don't touch `_instance`, so verify ownership before the cache
        # lookup.
        self._verify_owner_session()
        return super().query(
            sql, ttl=ttl, show_spinner=show_spinner, params=params, **kwargs
        )

    @classmethod
    def scope(cls) -> Literal["session"]:
        """Returns ``"session"``.

        Caller's rights Snowflake connections rely on per-session connection tokens and
        therefore must be session-scoped.
        """
        return "session"

    @classmethod
    def _read_token_file(cls) -> str:
        """Returns the contents of the Snowpark token file on disk."""
        with open(SNOWPARK_CONNECTION_TOKEN_FILE, encoding="utf-8") as token_file:
            return token_file.read()

    @classmethod
    def _get_connection_params(cls) -> dict[str, str | bool]:
        """Returns caller's rights connection parameters for the current session.

        Raises
        ------
            StreamlitAPIException: if ``SNOWFLAKE_ACCOUNT`` or ``SNOWFLAKE_HOST``
            is unset, the Snowpark token file is missing, or the caller's rights
            token header is missing.
        """
        # Local import needed to avoid cycles.
        from streamlit import context as st_context

        params = _get_container_connection_params()

        # Validate the token file exists, and read it.
        if not os.path.exists(SNOWPARK_CONNECTION_TOKEN_FILE):
            raise StreamlitAPIException(
                f"Token file `{SNOWPARK_CONNECTION_TOKEN_FILE}` not found. Is this app "
                "running in a Snowflake container environment?",
                error_id="snowflake-token-file-not-found",
            )
        login_token = cls._read_token_file()

        # Validate the token header exists, and read it.
        if SNOWPARK_USER_TOKEN_HEADER_NAME not in st_context.headers:
            raise StreamlitAPIException(
                "Token header not found. Is this app running with caller's "
                "rights enabled, and is this connection being created in an app "
                "execution thread?",
                error_id="snowflake-token-header-not-found",
            )
        user_token = st_context.headers[SNOWPARK_USER_TOKEN_HEADER_NAME]

        params["token"] = cls._build_callers_rights_token(login_token, user_token)

        return params

    @staticmethod
    def _build_callers_rights_token(login_token: str, user_token: str) -> str:
        """Returns the OAuth token that authenticates as the calling user.

        The mounted service token selects the format:

        - Contains ``.``: Snowpark Container Services expects
          ``<service token>.<user token>``.
        - No ``.``: Snowflake serverless compute mounts an opaque service token, and
          its user token header is already a complete caller's rights token, so the
          header is used alone.

        Whitespace around the service token, such as a trailing newline in the token
        file, is ignored.
        """
        # Snowflake documents neither token's format, and no environment variable
        # distinguishes serverless compute from Snowpark Container Services, so the
        # service token's shape is the only available signal. The opaque, dotless
        # serverless token and its complete header token were observed on a live
        # serverless deployment.
        login_token = login_token.strip()
        if "." in login_token:
            return f"{login_token}.{user_token}"
        return user_token

    def _connect(self, **kwargs: Any) -> InternalSnowflakeConnection:
        import snowflake.connector  # type:ignore[import]

        # We require qmark-style parameters everywhere for consistency across different
        # environments where SnowflakeConnections may be used.
        snowflake.connector.paramstyle = "qmark"

        params = self._get_connection_params()

        # Connect with the params we generated, overriding with user-specified params.
        return snowflake.connector.connect(**{**params, **kwargs})
