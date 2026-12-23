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

"""Public ``st.data`` decorator."""

from __future__ import annotations

from typing import TYPE_CHECKING, ParamSpec, TypeVar, cast, overload

from streamlit.errors import StreamlitAPIException
from streamlit.runtime.caching import cache_data
from streamlit.runtime.caching.cache_type import CacheType
from streamlit.runtime.caching.cache_utils import CachedFunc
from streamlit.runtime.metrics_util import gather_metrics

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable
    from datetime import timedelta

    from streamlit.runtime.freshness import FreshnessSignal

P = ParamSpec("P")
R = TypeVar("R")

_DATA_NODE_ATTRIBUTE = "_streamlit_data_node"


class _PollNotSpecified:
    """Sentinel that keeps the public ``poll`` default readable."""

    def __repr__(self) -> str:
        return '"1m"'


_POLL_UNSET = cast("str", _PollNotSpecified())


def _validate_reruns(reruns: list[str] | None) -> None:
    """Validate a static list of fragment keys."""
    if reruns is None:
        return
    if (
        not isinstance(reruns, list)
        or not reruns
        or any(not isinstance(key, str) or not key for key in reruns)
    ):
        raise StreamlitAPIException(
            "`reruns` must be a nonempty list of nonempty fragment keys, or `None`.",
            error_id="data-invalid-reruns",
        )


def _to_cached_func(func: Callable[P, R]) -> CachedFunc[P, R]:
    """Use an existing data cache or add a session-scoped one."""
    if isinstance(func, CachedFunc):
        if func._info.cache_type is not CacheType.DATA:
            raise StreamlitAPIException(
                "`st.data` can wrap `st.cache_data`, but not `st.cache_resource`.",
                error_id="data-requires-cache-data",
            )
        return func
    return cache_data(scope="session")(func)


class DataAPI:
    """Implements the public ``st.data`` decorator."""

    @overload
    def __call__(self, func: Callable[P, R]) -> CachedFunc[P, R]: ...

    @overload
    def __call__(
        self,
        *,
        freshness: (
            str | list[str] | FreshnessSignal | Callable[[], Hashable] | None
        ) = None,
        poll: float | timedelta | str = _POLL_UNSET,
        reruns: list[str] | None = None,
    ) -> Callable[[Callable[P, R]], CachedFunc[P, R]]: ...

    @gather_metrics("data")
    def __call__(
        self,
        func: Callable[P, R] | None = None,
        *,
        freshness: (
            str | list[str] | FreshnessSignal | Callable[[], Hashable] | None
        ) = None,
        poll: float | timedelta | str = _POLL_UNSET,
        reruns: list[str] | None = None,
    ) -> CachedFunc[P, R] | Callable[[Callable[P, R]], CachedFunc[P, R]]:
        """Declare a data function and optionally update its readers when data changes.

        ``st.data`` works with ``st.cache_data`` to keep cached results aligned
        with an external data source. Streamlit polls a lightweight signal while
        the app has connected sessions. When the signal changes, Streamlit
        invalidates the old results and reruns each open page that read them.

        Place ``@st.data`` outside ``@st.cache_data``. If the function has no
        ``st.cache_data`` decorator, Streamlit adds a session-scoped data cache,
        which keeps one result per argument set in each session.

        Parameters
        ----------
        func : callable
            The function to declare as data.

        freshness : str, list of str, FreshnessSignal, callable, or None
            The signal that identifies the current version of the data. This can
            be a Snowflake table, view, or dynamic table name; a list of those
            names; a signal from ``SnowflakeConnection.last_change()``; or a
            zero-argument function that returns a hashable version value.

            A lookup function must read the current value without caching it. For
            example, use ``conn.query(..., ttl=0)`` for a lookup query. Polls run
            without a session, so the lookup can't use ``st.session_state``,
            ``st.user``, or a caller's-rights connection.

            If this is ``None`` (default), Streamlit doesn't poll a signal or
            trigger live updates.

        poll : float, timedelta, or str
            How often Streamlit checks ``freshness`` while the app has connected
            sessions. This uses the same duration formats as ``st.cache_data``'s
            ``ttl`` parameter and defaults to ``"1m"``. ``poll`` can only be
            provided when ``freshness`` is provided.

        reruns : list of str or None
            The keys of fragments to rerun when the signal changes. Each entry
            must match a ``key`` on ``@st.fragment``. A key with no rendered
            fragment in a session is skipped.

            If this is ``None`` (default), Streamlit reruns the whole app. With a
            list, only the matching fragments rerun. The list is a promise that
            no other part of the page reads the function; during development,
            Streamlit warns when the function is called outside those fragments.

        Returns
        -------
        CachedFunc
            A callable data-cache wrapper. If ``func`` already has
            ``@st.cache_data``, this is the same wrapper.

        Examples
        --------
        Declare a file-backed loader and rerun only the fragment that displays it:

        .. code-block:: python
            :filename: streamlit_app.py

            from pathlib import Path
            from uuid import uuid4

            import streamlit as st

            data_file = Path("data.txt")
            data_file.touch(exist_ok=True)


            def current_version():
                return data_file.stat().st_mtime_ns


            @st.data(
                freshness=current_version,
                poll="1s",
                reruns=["latest-data"],
            )
            @st.cache_data(ttl="1d")
            def load_data():
                return data_file.read_text()


            @st.fragment(key="latest-data")
            def show_data():
                st.write(load_data())


            if st.button("Update data"):
                data_file.write_text(str(uuid4()))

            show_data()

        A cached function that calls a freshness-enabled function doesn't inherit
        its signal. Decorate the outer function with the same signal when its
        results and readers must update too.
        """

        def decorator(f: Callable[P, R]) -> CachedFunc[P, R]:
            if getattr(f, _DATA_NODE_ATTRIBUTE, False):
                raise StreamlitAPIException(
                    "A function can only have one `st.data` decorator.",
                    error_id="data-duplicate-decorator",
                )

            cached_func = _to_cached_func(f)
            _validate_reruns(reruns)

            if freshness is None:
                if poll is not _POLL_UNSET:
                    raise StreamlitAPIException(
                        "`poll` can only be used together with `freshness`.",
                        error_id="data-poll-without-freshness",
                    )
                if reruns is not None:
                    raise StreamlitAPIException(
                        "`reruns` can only be used together with `freshness`.",
                        error_id="data-reruns-without-freshness",
                    )
            else:
                from streamlit.runtime import freshness as freshness_runtime

                signal: FreshnessSignal | Callable[[], Hashable]
                if isinstance(freshness, (str, list)):
                    signal = freshness_runtime.create_snowflake_object_signal(freshness)
                elif isinstance(
                    freshness, freshness_runtime.FreshnessSignal
                ) or callable(freshness):
                    signal = freshness
                else:
                    raise StreamlitAPIException(
                        "`freshness` must be a Snowflake object name, a list of "
                        "Snowflake object names, a signal returned by "
                        "`SnowflakeConnection.last_change()`, a zero-argument lookup "
                        "function, or `None`.",
                        error_id="data-invalid-freshness",
                    )

                freshness_runtime.configure_cached_function(
                    cached_func,
                    signal=signal,
                    poll="1m" if poll is _POLL_UNSET else poll,
                    fragment_keys=reruns,
                )

            setattr(cached_func, _DATA_NODE_ATTRIBUTE, True)
            return cached_func

        if func is None:
            return decorator
        return decorator(func)


data = DataAPI()

__all__ = ["data"]
