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

from typing import TYPE_CHECKING, Any, Protocol, TypeAlias

from streamlit.errors import StreamlitAPIException
from streamlit.runtime.metrics_util import gather_metrics

if TYPE_CHECKING:
    from datetime import timedelta

    from pandas import DataFrame

    from streamlit.runtime.caching.cache_data_api import CachedDataFunc

    # The cached function behind a connection's query(), with its positional and
    # keyword arguments.
    QueryCall: TypeAlias = tuple[
        CachedDataFunc[..., DataFrame], tuple[Any, ...], dict[str, Any]
    ]


class _PreparableConnection(Protocol):
    def _resolve(self) -> Any: ...


class PreparedQuery:
    """A read-only query returned by ``conn.prepare()``.

    A prepared query holds the SQL and the ``.query()`` settings of a connection
    query. Run it with ``.query(params=...)``, or start it in the background with
    ``.prefetch(params=...)``. Both share the cache entry of ``conn.query()`` with
    the same SQL, parameters, and ``ttl``.

    Each call looks up the connection it runs on. When the prepared query was
    created from a connection defined in an imported module, that is the
    connection ``st.connection()`` currently returns.
    """

    def __init__(
        self,
        connection: _PreparableConnection,
        sql: str,
        *,
        ttl: float | int | timedelta | str | None,
        show_spinner: bool | str,
        query_kwargs: dict[str, Any],
    ) -> None:
        if "params" in query_kwargs:
            raise StreamlitAPIException(
                "`prepare()` doesn't take `params`. Pass them to `.query()` or "
                "`.prefetch()` on the prepared query instead.",
                error_id="prepared-query-params-in-prepare",
            )
        self._connection = connection
        self._sql = sql
        self._ttl = ttl
        self._show_spinner = show_spinner
        self._query_kwargs = query_kwargs

    def __repr__(self) -> str:
        return f"PreparedQuery({self._sql!r}, ttl={self._ttl!r})"

    def query(self, *, params: Any = None) -> DataFrame:
        """Run the query, or return its cached result.

        Parameters
        ----------
        params : list, tuple, dict, or None
            The parameters to bind to the query, as for ``conn.query()``.

        Returns
        -------
        pandas.DataFrame
            The result of the query.
        """
        cached_query, args, kwargs = self._query_call(params)
        return cached_query(*args, **kwargs)

    @gather_metrics("connection.prefetch")
    def prefetch(self, *, params: Any = None) -> None:
        """Start the query in the background and return immediately.

        If the result for these parameters is missing or past its ``ttl``,
        Streamlit runs the query on a background thread, so a later
        ``.query()`` with the same parameters reads it from the cache. For
        details, see ``prefetch`` on ``st.cache_data`` functions.

        Parameters
        ----------
        params : list, tuple, dict, or None
            The parameters to bind to the query, as for ``conn.query()``.
        """
        cached_query, args, kwargs = self._query_call(params)
        cached_query._prefetch(args, kwargs)

    def _query_call(self, params: Any) -> QueryCall:
        # Resolved once per call, so the cached function and the connection
        # instance ID in its arguments come from the same connection.
        connection = self._connection._resolve()
        result: QueryCall = connection._query_call(
            self._sql,
            ttl=self._ttl,
            show_spinner=self._show_spinner,
            params=params,
            **self._query_kwargs,
        )
        return result
