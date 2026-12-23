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

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from streamlit import env_util
from streamlit.errors import StreamlitAPIException
from streamlit.runtime import freshness
from streamlit.runtime.caching import cache_data
from streamlit.runtime.caching.cache_type import CacheType
from streamlit.runtime.caching.cache_utils import (
    CacheInvalidationToken,
    _make_value_key,
)


class _FakeCache:
    def __init__(self) -> None:
        self.clear_count = 0

    def clear(self) -> None:
        self.clear_count += 1


class _FakeCachedFunc:
    def __init__(self, function_key: str, *, background: bool = False) -> None:
        self._function_key = function_key
        self._info = SimpleNamespace(
            refresh_mode="background" if background else "foreground",
            is_async=False,
        )
        self._freshness_binding: freshness.FreshnessBinding | None = None

    def _set_freshness_binding(self, binding: freshness.FreshnessBinding) -> None:
        self._freshness_binding = binding


class _FakeAppSession:
    def __init__(self, session_id: str, fragments: dict[str, list[str]]) -> None:
        self.id = session_id
        self._fragments = fragments

    def resolve_freshness_fragment_keys(
        self, fragment_keys: tuple[str, ...]
    ) -> list[str]:
        return [
            fragment_id
            for key in fragment_keys
            for fragment_id in self._fragments.get(key, [])
        ]

    def has_fragment(self, fragment_id: str) -> bool:
        return any(
            fragment_id in fragment_ids for fragment_ids in self._fragments.values()
        )


@pytest.fixture
def manager(monkeypatch: pytest.MonkeyPatch) -> freshness._FreshnessManager:
    """Provide an isolated manager that uses read-time polling."""
    isolated = freshness._FreshnessManager()
    monkeypatch.setattr(freshness, "_manager", isolated)
    monkeypatch.setattr(env_util, "IS_EMSCRIPTEN", True)
    return isolated


def test_lookup_signal_requires_zero_arguments() -> None:
    """Lookup signals reject functions that need call-time values."""

    def lookup(value: str) -> str:
        return value

    with pytest.raises(
        StreamlitAPIException, match="freshness lookup must take no arguments"
    ):
        freshness.create_lookup_signal(lookup)


def test_additional_cache_key_data_changes_value_key() -> None:
    """The signal component separates otherwise identical cached calls."""

    def load(value: int) -> int:
        return value

    first = _make_value_key(
        CacheType.DATA,
        load,
        (1,),
        {},
        None,
        additional_hash_data=("signal", 1),
    )
    second = _make_value_key(
        CacheType.DATA,
        load,
        (1,),
        {},
        None,
        additional_hash_data=("signal", 2),
    )

    assert first != second


def test_shared_signal_uses_shortest_poll_interval(
    manager: freshness._FreshnessManager,
) -> None:
    """Functions sharing one signal also share its fastest requested poll."""
    signal = freshness.create_signal("signal", lambda: "current")
    freshness.configure_cached_function(
        _FakeCachedFunc("slow"),  # type: ignore[arg-type]
        signal=signal,
        poll=60,
    )
    freshness.configure_cached_function(
        _FakeCachedFunc("fast"),  # type: ignore[arg-type]
        signal=signal,
        poll=5,
    )

    assert manager._signals["signal"].poll_seconds == 5


def test_redefined_function_releases_old_short_poll_interval(
    manager: freshness._FreshnessManager,
) -> None:
    """A replaced declaration no longer pins its signal to an obsolete interval."""
    signal = freshness.create_signal("signal", lambda: "current")
    freshness.configure_cached_function(
        _FakeCachedFunc("function"),  # type: ignore[arg-type]
        signal=signal,
        poll=5,
    )
    freshness.configure_cached_function(
        _FakeCachedFunc("function"),  # type: ignore[arg-type]
        signal=signal,
        poll=60,
    )

    assert manager._signals["signal"].poll_seconds == 60


def test_signal_move_clears_function_caches(
    manager: freshness._FreshnessManager,
) -> None:
    """A moved signal advances its key and drops every old function entry."""
    value = ["first"]
    signal = freshness.create_signal("signal", lambda: value[0])
    cached_func = _FakeCachedFunc("function")
    binding = freshness.configure_cached_function(
        cached_func,  # type: ignore[arg-type]
        signal=signal,
        poll=60,
    )
    cache = _FakeCache()
    first_key, first_generation = freshness.get_cache_key(binding)
    manager._functions["function"].caches.add(cache)  # type: ignore[arg-type]
    value[0] = "second"
    manager._check_signal(manager._signals["signal"])
    second_key, second_generation = freshness.get_cache_key(binding)

    assert cache.clear_count == 1
    assert second_generation == first_generation + 1
    assert second_key != first_key


def test_freshness_binding_recomputes_cached_data_after_signal_move(
    manager: freshness._FreshnessManager,
) -> None:
    """The internal binding changes real cache-data behavior end to end."""
    signal_value = ["first"]
    calls = [0]

    @cache_data(show_spinner=False)
    def load(value: int) -> tuple[str, int, int]:
        calls[0] += 1
        return signal_value[0], value, calls[0]

    freshness.configure_cached_function(
        load,
        signal=freshness.create_signal("signal", lambda: signal_value[0]),
        poll=60,
    )

    assert load(1) == ("first", 1, 1)
    assert load(1) == ("first", 1, 1)
    signal_value[0] = "second"
    manager._check_signal(manager._signals["signal"])

    assert load(1) == ("second", 1, 2)


def test_failed_poll_keeps_last_value_and_cache(
    manager: freshness._FreshnessManager,
) -> None:
    """A failed poll retains the last successful generation and entries."""
    should_fail = [False]

    def reader() -> str:
        if should_fail[0]:
            raise RuntimeError("unavailable")
        return "current"

    signal = freshness.create_signal("signal", reader)
    cached_func = _FakeCachedFunc("function")
    binding = freshness.configure_cached_function(
        cached_func,  # type: ignore[arg-type]
        signal=signal,
        poll=60,
    )
    cache = _FakeCache()
    _, generation = freshness.get_cache_key(binding)
    manager._functions["function"].caches.add(cache)  # type: ignore[arg-type]

    should_fail[0] = True
    manager._check_signal(manager._signals["signal"])

    assert freshness.get_cache_key(binding)[1] == generation
    assert cache.clear_count == 0


def test_first_success_after_failure_invalidates_and_advances(
    manager: freshness._FreshnessManager,
) -> None:
    """A poll that recovers from no value updates sessions off the TTL-only key."""
    should_fail = [True]

    def reader() -> str:
        if should_fail[0]:
            raise RuntimeError("unavailable")
        return "current"

    cached_func = _FakeCachedFunc("function")
    binding = freshness.configure_cached_function(
        cached_func,  # type: ignore[arg-type]
        signal=freshness.create_signal("signal", reader),
        poll=60,
    )
    cache = _FakeCache()
    manager._functions["function"].caches.add(cache)  # type: ignore[arg-type]

    assert freshness.get_cache_key(binding) == (None, 0)
    should_fail[0] = False
    manager._check_signal(manager._signals["signal"])

    key, generation = freshness.get_cache_key(binding)
    assert key is not None
    assert generation == 1
    assert cache.clear_count == 1


def test_default_snowflake_signal_uses_last_change() -> None:
    """Name signals are created through the default Snowflake connection."""
    expected = freshness.create_signal("snowflake:objects", lambda: 1)
    connection = MagicMock()
    connection.last_change.return_value = expected

    with patch(
        "streamlit.runtime.connection_factory.connection_factory",
        return_value=connection,
    ) as connection_factory:
        actual = freshness.create_snowflake_object_signal(["db.schema.a", "b"])

    connection_factory.assert_called_once_with("snowflake")
    connection.last_change.assert_called_once_with(["db.schema.a", "b"])
    assert actual is expected


@pytest.mark.parametrize(
    ("fragment_keys", "explicit_fragments", "expected_fragments"),
    [
        (None, None, None),
        (None, {"fragment-a"}, ("fragment-a",)),
        (("charts",), None, ("fragment-a", "fragment-b")),
    ],
)
def test_session_update_targeting(
    manager: freshness._FreshnessManager,
    fragment_keys: tuple[str, ...] | None,
    explicit_fragments: set[str] | None,
    expected_fragments: tuple[str, ...] | None,
) -> None:
    """Session plans default to the app and honor either version's fragment list."""
    signal = freshness.create_signal("signal", lambda: "current")
    cached_func = _FakeCachedFunc("function")
    binding = freshness.configure_cached_function(
        cached_func,  # type: ignore[arg-type]
        signal=signal,
        poll=60,
        fragment_keys=fragment_keys,
    )
    cache = _FakeCache()
    session = freshness._SessionState(
        calls_by_fragment={
            None: {
                ("function", id(cache), "old-key"): freshness._RecordedCall(
                    function_id="function",
                    signal_generation=1,
                    cache=cache,  # type: ignore[arg-type]
                    value_key="old-key",
                    args=(),
                    kwargs={},
                )
            }
        }
    )
    if explicit_fragments is not None:
        session.explicit_fragments["function"] = explicit_fragments
    manager._sessions["session"] = session
    app_session = _FakeAppSession("session", {"charts": ["fragment-a", "fragment-b"]})

    plan = freshness.prepare_session_update(
        app_session,  # type: ignore[arg-type]
        {binding.signal_id: 2},
    )

    assert plan is not None
    assert plan.fragment_ids == expected_fragments


def test_session_update_targets_all_rendered_explicit_fragments(
    manager: freshness._FreshnessManager,
) -> None:
    """Multiple declarations coalesce and removed fragments are skipped."""
    signal = freshness.create_signal("signal", lambda: "current")
    binding = freshness.configure_cached_function(
        _FakeCachedFunc("function"),  # type: ignore[arg-type]
        signal=signal,
        poll=60,
    )
    cache = _FakeCache()
    manager._sessions["session"] = freshness._SessionState(
        calls_by_fragment={
            "fragment-a": {
                ("function", id(cache), "old-key"): freshness._RecordedCall(
                    function_id="function",
                    signal_generation=1,
                    cache=cache,  # type: ignore[arg-type]
                    value_key="old-key",
                    args=(),
                    kwargs={},
                )
            }
        },
        explicit_fragments={
            "function": {"fragment-a", "fragment-b", "removed-fragment"}
        },
    )

    plan = freshness.prepare_session_update(
        _FakeAppSession(
            "session",
            {"rendered": ["fragment-a", "fragment-b"]},
        ),  # type: ignore[arg-type]
        {binding.signal_id: 2},
    )

    assert plan is not None
    assert plan.fragment_ids is not None
    assert set(plan.fragment_ids) == {"fragment-a", "fragment-b"}


def test_fragment_registration_warns_for_earlier_outside_reads(
    manager: freshness._FreshnessManager,
) -> None:
    """Listing a function detects reads that happened earlier in the full run."""
    cache = _FakeCache()
    recorded_call = freshness._RecordedCall(
        function_id="function",
        signal_generation=1,
        cache=cache,  # type: ignore[arg-type]
        value_key="key",
        args=(),
        kwargs={},
    )
    manager._sessions["session"] = freshness._SessionState(
        calls_by_fragment={
            None: {("function", id(cache), "main"): recorded_call},
            "already-listed": {
                ("function", id(cache), "listed"): recorded_call,
            },
            "unlisted": {("function", id(cache), "unlisted"): recorded_call},
        },
        explicit_fragments={"function": {"already-listed"}},
    )

    with (
        patch(
            "streamlit.runtime.freshness.config.get_option",
            return_value=True,
        ),
        patch(
            "streamlit.runtime.scriptrunner_utils.script_run_context."
            "get_script_run_ctx",
            return_value=SimpleNamespace(session_id="session"),
        ),
        patch.object(freshness._LOGGER, "warning") as warning,
    ):
        binding = freshness.FreshnessBinding(
            function_id="function",
            signal_id="signal",
        )
        freshness.register_fragment_dependency(binding, "newly-listed")
        freshness.register_fragment_dependency(binding, "newly-listed")

    assert warning.call_count == 2
    assert all(
        "outside its listed fragments" in call.args[0]
        for call in warning.call_args_list
    )
    assert manager._sessions["session"].warned_locations == {
        ("function", None),
        ("function", "unlisted"),
    }


def test_outside_read_after_fragment_registration_warns(
    manager: freshness._FreshnessManager,
) -> None:
    """A read after the fragment declaration keeps the existing warning path."""
    cached_func = _FakeCachedFunc("function")
    binding = freshness.configure_cached_function(
        cached_func,  # type: ignore[arg-type]
        signal=freshness.create_signal("signal", lambda: "current"),
        poll=60,
    )
    manager._sessions["session"] = freshness._SessionState(
        explicit_fragments={"function": {"listed"}},
    )
    cache = _FakeCache()

    with (
        patch(
            "streamlit.runtime.freshness.config.get_option",
            return_value=True,
        ),
        patch(
            "streamlit.runtime.scriptrunner_utils.script_run_context."
            "get_script_run_ctx",
            return_value=SimpleNamespace(
                session_id="session",
                fragment_storage=MagicMock(),
            ),
        ),
        patch(
            "streamlit.runtime.scriptrunner_utils.script_run_context.ThreadState.get",
            return_value=SimpleNamespace(fragment_id=None),
        ),
        patch.object(freshness._LOGGER, "warning") as warning,
    ):
        manager.record_cached_call(
            binding,
            cache=cache,  # type: ignore[arg-type]
            value_key="key",
            args=(),
            kwargs={},
            signal_generation=1,
        )

    warning.assert_called_once()
    assert "outside its listed fragments" in warning.call_args.args[0]
    assert manager._sessions["session"].warned_locations == {("function", None)}


def test_background_plan_keeps_each_argument_set(
    manager: freshness._FreshnessManager,
) -> None:
    """Precompute includes every distinct call from the current page."""
    signal = freshness.create_signal("signal", lambda: "current")
    cached_func = _FakeCachedFunc("function", background=True)
    binding = freshness.configure_cached_function(
        cached_func,  # type: ignore[arg-type]
        signal=signal,
        poll=60,
    )
    cache = _FakeCache()
    calls = {}
    for value in (1, 2):
        value_key = f"old-key-{value}"
        call_key = ("function", id(cache), value_key)
        calls[call_key] = freshness._RecordedCall(
            function_id="function",
            signal_generation=1,
            cache=cache,  # type: ignore[arg-type]
            value_key=value_key,
            args=(value,),
            kwargs={},
        )
    manager._sessions["session"] = freshness._SessionState(
        calls_by_fragment={None: calls}
    )

    plan = freshness.prepare_session_update(
        _FakeAppSession("session", {}),  # type: ignore[arg-type]
        {binding.signal_id: 2},
    )

    assert plan is not None
    assert {call.args for call in plan.precompute_calls} == {(1,), (2,)}


def test_stale_signal_generation_cannot_write_cache_result(
    manager: freshness._FreshnessManager,
) -> None:
    """A computation for an old signal key cannot repopulate it after a move."""
    cached_func = _FakeCachedFunc("function")
    binding = freshness.configure_cached_function(
        cached_func,  # type: ignore[arg-type]
        signal=freshness.create_signal("signal", lambda: "current"),
        poll=60,
    )
    freshness.get_cache_key(binding)
    cache = MagicMock()
    cache.write_result_if_current.return_value = True
    token = CacheInvalidationToken(generation=0, key_generation=0)

    assert freshness.write_cache_result_if_current(
        binding,
        1,
        cache=cache,
        value_key="old-key",
        value="value",
        messages=[],
        invalidation_token=token,
    )

    manager._signals["signal"].generation = 2
    assert not freshness.write_cache_result_if_current(
        binding,
        1,
        cache=cache,
        value_key="old-key",
        value="value",
        messages=[],
        invalidation_token=token,
    )
    cache.write_result_if_current.assert_called_once()
