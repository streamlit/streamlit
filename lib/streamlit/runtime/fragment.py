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
import inspect
import threading
from abc import abstractmethod
from collections.abc import Callable, Container, Iterator, Sequence
from copy import deepcopy
from dataclasses import dataclass
from enum import Enum, auto
from functools import wraps
from typing import TYPE_CHECKING, Any, Final, NoReturn, Protocol, TypeVar, overload

from streamlit import env_util
from streamlit.error_util import handle_user_script_exception
from streamlit.errors import (
    FragmentHandledException,
    FragmentStorageKeyError,
    StreamlitAPIException,
    StreamlitDuplicateElementKey,
    StreamlitInvalidLayoutContextError,
)
from streamlit.logger import get_logger
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.runtime.metrics_util import gather_metrics
from streamlit.runtime.scriptrunner_utils.exceptions import (
    RerunException,
    StopException,
)
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    RunLocation,
    ScriptRunContext,
    ThreadState,
    get_script_run_ctx,
)
from streamlit.time_util import time_to_seconds
from streamlit.type_util import get_object_name
from streamlit.util import calc_hash

if TYPE_CHECKING:
    from datetime import timedelta

    from streamlit.delta_generator import DeltaGenerator
    from streamlit.runtime.outside_container_wrapper import OutsideContainerWrapper

_LOGGER: Final = get_logger(__name__)

# ``st.rerun(scope=...)`` reads these two values as level names, so they cannot
# double as fragment keys.
_RESERVED_FRAGMENT_KEYS: Final = frozenset({"app", "fragment"})


def _check_not_parallel_worker(api_name: str) -> None:
    """Raise StreamlitInvalidLayoutContextError if called from a parallel fragment worker on initial load."""
    try:
        ts = ThreadState.get()
    except RuntimeError:
        return

    if ts.is_parallel_worker:
        raise StreamlitInvalidLayoutContextError(
            f"`{api_name}` cannot be called from a parallel fragment during "
            f"the initial page load, because parallel fragments run "
            f"concurrently on separate threads where `{api_name}` is not "
            f"safe.\n\n"
            f"To fix this, gate the call behind a widget interaction "
            f"(e.g., `if st.button(...):`) so it runs during a sequential "
            f"fragment rerun instead.",
            error_id="parallel-fragment-unsafe-api-on-initial-load",
        )


F = TypeVar("F", bound=Callable[..., Any])
Fragment = Callable[[], Any]


class _FragmentLifetime(Enum):
    """The rerun boundary that can remove a fragment."""

    # Removed when its parent executes without re-registering it, or when its
    # parent is itself removed.
    PARENT_SCOPED = auto()
    # Retained across fragment reruns and removed only by full-app cleanup.
    FULL_APP_SCOPED = auto()


class FragmentStorage(Protocol):
    """A key-value store for Fragments. Used to implement the @st.fragment decorator.

    We intentionally define this as its own protocol despite how generic it appears to
    be at first glance. The reason why is that, in any case where fragments aren't just
    stored as Python closures in memory, storing and retrieving Fragments will generally
    involve serializing and deserializing function bytecode, which is a tricky aspect
    to implementing FragmentStorages that won't generally appear with our other *Storage
    protocols.
    """

    @abstractmethod
    def clear(
        self,
        new_fragment_ids: frozenset[str] | None = None,
    ) -> None:
        """Remove all fragments saved in this FragmentStorage unless listed in
        new_fragment_ids.
        """
        raise NotImplementedError

    @abstractmethod
    def lookup(self, key: str) -> Fragment:
        """Look up a fragment to re-execute.

        Called during fragment reruns from the script thread.
        """
        raise NotImplementedError

    @abstractmethod
    def register(
        self,
        key: str,
        fragment: Fragment,
        *,
        parent_fragment_id: str | None = None,
        target_key: str | None = None,
        lifetime: _FragmentLifetime = _FragmentLifetime.PARENT_SCOPED,
    ) -> None:
        """Store a fragment definition.

        Called during script execution from the main thread or worker threads
        (nested fragments in parallel execution).

        parent_fragment_id
            The fragment id of the enclosing ``@st.fragment`` when this fragment is
            nested, or ``None`` for a top-level fragment.

        target_key
            The user-facing name from ``@st.fragment(key=...)``. When set, the
            fragment id is indexed under this name so ``st.rerun(<key>)`` can
            resolve it. A name may map to several ids if the fragment function is
            called from multiple sites.

        lifetime
            The rerun boundary that can remove the fragment. Parent-scoped fragments
            are removed when an enclosing fragment reruns without registering them.
            Full-app-scoped fragments survive fragment reruns and are removed only
            when a full app run does not register them.
        """
        raise NotImplementedError

    @abstractmethod
    def resolve_target(self, target: str | Sequence[str]) -> list[str]:
        """Resolve one or more ``@st.fragment(key=...)`` names to fragment ids.

        Returns the ids in a stable order, with each name expanding to every
        registered call site of that fragment. Raises ``StreamlitAPIException`` if
        any name has no registered fragment.
        """
        raise NotImplementedError

    @abstractmethod
    def clear_stale_descendants(
        self,
        root_fragment_id: str,
        newly_registered_ids: frozenset[str],
    ) -> list[str]:
        """Remove stale parent-scoped descendants of ``root_fragment_id``.

        Starting at the cleanup root, re-registered children are retained and
        reconciled recursively. Missing parent-scoped children are removed along
        with their stale parent-scoped descendants. A missing full-app-scoped
        child and its previously registered subtree are retained.

        Returns the removed fragment IDs so callers can react, such as cancelling
        frontend auto-rerun timers.
        """
        raise NotImplementedError

    @abstractmethod
    def registration_sequence(self) -> int:
        """Return a cursor for registrations written via ``register``."""
        raise NotImplementedError

    @abstractmethod
    def ids_registered_after(self, registration_sequence: int) -> frozenset[str]:
        """Return fragment ids whose current registration was written later."""
        raise NotImplementedError

    @abstractmethod
    def order_fragment_ids(self, fragment_ids: list[str]) -> list[str]:
        """Return a stable ordering that keeps queued ancestors before descendants."""
        raise NotImplementedError

    @abstractmethod
    def has_ancestor_in(self, fragment_id: str, candidate_ids: Container[str]) -> bool:
        """Return whether any ancestor of ``fragment_id`` is in ``candidate_ids``."""
        raise NotImplementedError

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete the fragment corresponding to the given key.

        Implementations are not required to be thread-safe; callers should
        only invoke this from the script thread.
        """
        raise NotImplementedError

    @abstractmethod
    def contains(self, key: str) -> bool:
        """Return whether the given key is present in this FragmentStorage.

        May be called from non-script threads (e.g. the event loop). Implementations
        should be safe to call without external synchronization.
        """
        raise NotImplementedError

    @abstractmethod
    def register_outside_wrapper(
        self, fragment_id: str, container_id: str, wrapper: OutsideContainerWrapper
    ) -> None:
        """Store the implicit wrapper for a (fragment, outside container) pair."""
        raise NotImplementedError

    @abstractmethod
    def get_outside_wrapper(
        self, fragment_id: str, container_id: str
    ) -> OutsideContainerWrapper | None:
        """Return the cached wrapper for a (fragment, outside container) pair."""
        raise NotImplementedError

    @abstractmethod
    def outside_wrappers_for(self, fragment_id: str) -> list[OutsideContainerWrapper]:
        """Return all wrapper records belonging to the given fragment."""
        raise NotImplementedError

    @abstractmethod
    def evict_outside_wrappers_created_by(self, fragment_id: str) -> None:
        """Drop every wrapper whose outside container was created by the given
        fragment's scope. Called when that fragment reruns and is about to rebuild
        those containers.
        """
        raise NotImplementedError

    @abstractmethod
    def clear_outside_wrappers(self) -> None:
        """Drop every stored wrapper record.

        Called at the start of a full app run, before the main script recreates
        its outside containers as new DG objects. Wrappers must survive a full
        run so the fragment reruns that follow it can reuse them, so clearing
        happens before — not after — the script body executes.
        """
        raise NotImplementedError


# NOTE: Ideally, we'd like to add a MemoryFragmentStorageStatProvider implementation to
# keep track of memory usage due to fragments, but doing something like this ends up
# being difficult in practice as the memory usage of a closure is hard to measure (the
# vendored implementation of pympler.asizeof that we use elsewhere is unable to measure
# the size of a function).
class MemoryFragmentStorage(FragmentStorage):
    """A simple, memory-backed implementation of FragmentStorage.

    MemoryFragmentStorage is just a wrapper around a plain Python dict that complies with
    the FragmentStorage protocol. A single lock guards the fragment closures plus the
    ancestry, lifetime, and registration metadata that need to stay in sync with them.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fragments: dict[str, Fragment] = {}
        # Enclosing fragment id for nested fragments; top-level fragments use None.
        self._parent_by_id: dict[str, str | None] = {}
        # Rerun boundary that may remove each fragment.
        self._lifetime_by_id: dict[str, _FragmentLifetime] = {}
        self._registration_sequence_by_id: dict[str, int] = {}
        self._registration_sequence = 0
        self._outside_wrappers: dict[tuple[str, str], OutsideContainerWrapper] = {}
        # User-facing fragment name -> registered fragment ids (one per call site).
        # Uses dict[str, None] for O(1) membership checks with stable insertion order.
        self._ids_by_target_key: dict[str, dict[str, None]] = {}
        self._target_key_by_id: dict[str, str] = {}

    def _iter_ancestor_ids(self, fragment_id: str) -> Iterator[str]:
        """Yield ancestors from the immediate parent outward.

        Stops on missing parents or malformed cycles.
        """
        seen_ids = {fragment_id}
        current = fragment_id

        while True:
            parent_id = self._parent_by_id.get(current)
            if parent_id is None or parent_id in seen_ids:
                return

            yield parent_id
            seen_ids.add(parent_id)
            current = parent_id

    def _index_target_key(self, fragment_id: str, target_key: str | None) -> None:
        """Add or update the mapping from ``target_key`` to ``fragment_id``.

        If this fragment was previously indexed under a different key, the old
        entry is removed first so each fragment id maps to at most one key.
        """
        if self._target_key_by_id.get(fragment_id) != target_key:
            self._unindex_target_key(fragment_id)
        if target_key is not None:
            self._target_key_by_id[fragment_id] = target_key
            self._ids_by_target_key.setdefault(target_key, {})[fragment_id] = None

    def _unindex_target_key(self, fragment_id: str) -> None:
        """Remove fragment_id from the key-to-id index."""
        target_key = self._target_key_by_id.pop(fragment_id, None)
        if target_key is None:
            return
        ids = self._ids_by_target_key.get(target_key)
        if ids is not None and fragment_id in ids:
            del ids[fragment_id]
            if not ids:
                del self._ids_by_target_key[target_key]

    def _remove(self, fragment_id: str, *, evict_wrappers: bool = True) -> None:
        del self._fragments[fragment_id]
        self._parent_by_id.pop(fragment_id, None)
        self._lifetime_by_id.pop(fragment_id, None)
        self._registration_sequence_by_id.pop(fragment_id, None)
        self._unindex_target_key(fragment_id)
        if evict_wrappers:
            self._outside_wrappers = {
                key: wrapper
                for key, wrapper in self._outside_wrappers.items()
                if key[0] != fragment_id
            }

    def clear(self, new_fragment_ids: frozenset[str] | None = None) -> None:
        with self._lock:
            if new_fragment_ids is None:
                new_fragment_ids = frozenset()

            for fragment_id in list(self._fragments):
                if fragment_id not in new_fragment_ids:
                    self._remove(fragment_id, evict_wrappers=False)

    def lookup(self, key: str) -> Fragment:
        try:
            return self._fragments[key]
        except KeyError as e:
            raise FragmentStorageKeyError(str(e))

    def register(
        self,
        key: str,
        fragment: Fragment,
        *,
        parent_fragment_id: str | None = None,
        target_key: str | None = None,
        lifetime: _FragmentLifetime = _FragmentLifetime.PARENT_SCOPED,
    ) -> None:
        with self._lock:
            self._registration_sequence += 1
            self._fragments[key] = fragment
            self._parent_by_id[key] = parent_fragment_id
            self._lifetime_by_id[key] = lifetime
            self._registration_sequence_by_id[key] = self._registration_sequence
            self._index_target_key(key, target_key)

    def resolve_target(self, target: str | Sequence[str]) -> list[str]:
        """Resolve one or more ``@st.fragment(key=...)`` names to fragment ids."""
        names = [target] if isinstance(target, str) else list(target)
        if not names:
            raise StreamlitAPIException(
                "st.rerun() was called with an empty scope. "
                "Pass a fragment key, a list of keys, 'app', or 'fragment'.",
                error_id="rerun-empty-scope",
            )
        with self._lock:
            resolved: dict[str, None] = {}
            for name in names:
                ids = self._ids_by_target_key.get(name)
                if not ids:
                    raise StreamlitAPIException(
                        f"No fragment found for target '{name}'. Pass the same "
                        f"`key` you set on `@st.fragment(key=...)`, and make sure "
                        f"that fragment has rendered at least once.",
                        error_id="rerun-unknown-fragment-key",
                    )
                for fragment_id in ids:
                    resolved[fragment_id] = None
            return list(resolved)

    def clear_stale_descendants(
        self,
        root_fragment_id: str,
        newly_registered_ids: frozenset[str],
    ) -> list[str]:
        """Drop stale parent-scoped descendants under ``root_fragment_id``.

        Traverse from the cleanup root through children that executed or are being
        removed. A retained full-app-scoped child stops traversal into its
        previously registered subtree.
        """

        with self._lock:
            children_by_parent: dict[str | None, list[str]] = {}
            for fragment_id, parent_fragment_id in self._parent_by_id.items():
                children_by_parent.setdefault(parent_fragment_id, []).append(
                    fragment_id
                )

            parents_to_reconcile = [root_fragment_id]
            visited_ids = {root_fragment_id}
            to_remove: list[str] = []
            parent_index = 0

            while parent_index < len(parents_to_reconcile):
                parent_fragment_id = parents_to_reconcile[parent_index]
                parent_index += 1

                for fragment_id in children_by_parent.get(parent_fragment_id, []):
                    if fragment_id in visited_ids:
                        continue
                    visited_ids.add(fragment_id)

                    if fragment_id in newly_registered_ids:
                        parents_to_reconcile.append(fragment_id)
                    elif (
                        self._lifetime_by_id.get(
                            fragment_id, _FragmentLifetime.PARENT_SCOPED
                        )
                        is not _FragmentLifetime.FULL_APP_SCOPED
                    ):
                        to_remove.append(fragment_id)
                        parents_to_reconcile.append(fragment_id)

            for fragment_id in to_remove:
                self._remove(fragment_id)
            return to_remove

    def registration_sequence(self) -> int:
        with self._lock:
            return self._registration_sequence

    def ids_registered_after(self, registration_sequence: int) -> frozenset[str]:
        with self._lock:
            return frozenset(
                fragment_id
                for fragment_id, fragment_registration_sequence in (
                    self._registration_sequence_by_id.items()
                )
                if fragment_registration_sequence > registration_sequence
            )

    def order_fragment_ids(self, fragment_ids: list[str]) -> list[str]:
        """Run queued ancestors before descendants while preserving FIFO otherwise."""
        with self._lock:
            remaining_fragment_ids = list(fragment_ids)
            ordered_fragment_ids = []

            while remaining_fragment_ids:
                queued_fragment_ids = set(remaining_fragment_ids)

                for index, fragment_id in enumerate(remaining_fragment_ids):
                    if not self._has_ancestor_in_unlocked(
                        fragment_id, queued_fragment_ids
                    ):
                        ordered_fragment_ids.append(fragment_id)
                        del remaining_fragment_ids[index]
                        break
                else:
                    # Preserve the original order if the parent mapping is malformed.
                    ordered_fragment_ids.extend(remaining_fragment_ids)
                    break

            return ordered_fragment_ids

    def has_ancestor_in(self, fragment_id: str, candidate_ids: Container[str]) -> bool:
        with self._lock:
            return self._has_ancestor_in_unlocked(fragment_id, candidate_ids)

    def _has_ancestor_in_unlocked(
        self, fragment_id: str, candidate_ids: Container[str]
    ) -> bool:
        """Return whether any ancestor of ``fragment_id`` is in ``candidate_ids``.

        Callers must hold ``self._lock``; use ``has_ancestor_in`` from outside
        the lock. Extracted so ``order_fragment_ids`` (which already holds the
        lock while walking the queue) and ``has_ancestor_in`` can share the
        same predicate without deadlocking or drifting apart.
        """
        return any(
            ancestor_id in candidate_ids
            for ancestor_id in self._iter_ancestor_ids(fragment_id)
        )

    def delete(self, key: str) -> None:
        with self._lock:
            try:
                self._remove(key)
            except KeyError as e:
                raise FragmentStorageKeyError(str(e))

    def contains(self, key: str) -> bool:
        with self._lock:
            return key in self._fragments

    def register_outside_wrapper(
        self, fragment_id: str, container_id: str, wrapper: OutsideContainerWrapper
    ) -> None:
        with self._lock:
            self._outside_wrappers[fragment_id, container_id] = wrapper

    def get_outside_wrapper(
        self, fragment_id: str, container_id: str
    ) -> OutsideContainerWrapper | None:
        with self._lock:
            return self._outside_wrappers.get((fragment_id, container_id))

    def outside_wrappers_for(self, fragment_id: str) -> list[OutsideContainerWrapper]:
        with self._lock:
            return [
                wrapper
                for (
                    stored_fragment_id,
                    _container_id,
                ), wrapper in self._outside_wrappers.items()
                if stored_fragment_id == fragment_id
            ]

    def evict_outside_wrappers_created_by(self, fragment_id: str) -> None:
        with self._lock:
            self._outside_wrappers = {
                key: wrapper
                for key, wrapper in self._outside_wrappers.items()
                if wrapper.creating_fragment_id != fragment_id
            }

    def clear_outside_wrappers(self) -> None:
        with self._lock:
            self._outside_wrappers.clear()

    def __deepcopy__(self, memo: dict[int, object]) -> NoReturn:
        raise TypeError(
            "MemoryFragmentStorage does not support deepcopy; "
            "it holds a threading.Lock and shared mutable state."
        )

    def __copy__(self) -> NoReturn:
        raise TypeError(
            "MemoryFragmentStorage does not support copy; "
            "it holds a threading.Lock and shared mutable state."
        )


def _reset_outside_wrappers(
    fragment_storage: FragmentStorage, fragment_id: str
) -> None:
    """Re-emit and reset every wrapper belonging to a fragment before it reruns.

    Re-emitting sends a fresh add_block delta so the frontend doesn't garbage-
    collect the wrapper as stale. Resetting the cursor returns its index to 0 so
    the fragment's children overwrite in place instead of accumulating.

    Each re-emitted delta carries ``fragment_id`` so the frontend's
    ``ClearStaleNodeVisitor`` can recognize the wrapper as fragment-owned and
    garbage-collect children that weren't re-emitted — otherwise a fragment
    that shrinks its element count leaves stale children behind.
    """
    from streamlit.cursor import RunningCursor
    from streamlit.delta_generator import _enqueue_add_block

    # See docstring — tag wrappers with fragment_id for stale-child GC.
    with ThreadState.scoped(fragment_id=fragment_id):
        for wrapper in fragment_storage.outside_wrappers_for(fragment_id):
            _enqueue_add_block(
                wrapper.creation_delta_path,
                wrapper.block_proto,
                agent_props=wrapper.agent_props,
            )

            wrapper_cursor = wrapper.delta_generator._cursor
            if not isinstance(wrapper_cursor, RunningCursor):
                # LockedCursor (st.empty wrappers) always points at index 0.
                continue
            wrapper_cursor.reset()


@dataclass(frozen=True, slots=True)
class _FragmentIdentity:
    """Definition and call-site IDs for one fragment invocation.

    ``definition_id`` is shared by every call site and is what duplicate-key
    detection compares. ``fragment_id`` is unique per delta path.
    """

    definition_id: str
    fragment_id: str


def _make_fragment_identity(
    func: Callable[..., Any],
    *,
    delta_path: str,
    additional_hash_info: str,
) -> _FragmentIdentity:
    """Build the definition ID and call-site ID from one ``{module}.{qualname}`` token."""
    # Keep additional_hash_info after delta_path so fragment IDs stay
    # byte-identical to earlier releases. Hashing definition_id + delta_path
    # would change dialog fragment IDs, the fragment_id stored on widget
    # metadata, and run_every auto-rerun targets.
    definition_token = f"{func.__module__}.{get_object_name(func)}"
    return _FragmentIdentity(
        definition_id=f"{definition_token}{additional_hash_info}",
        fragment_id=calc_hash(f"{definition_token}{delta_path}{additional_hash_info}"),
    )


def _fragment(
    func: F | None = None,
    *,
    run_every: int | float | timedelta | str | None = None,
    rerun_on: Sequence[Callable[..., Any]] | None = None,
    parallel: bool = False,
    key: str | int | None = None,
    additional_hash_info: str = "",
    lifetime: _FragmentLifetime = _FragmentLifetime.PARENT_SCOPED,
) -> Callable[[F], F] | F:
    """Contains the actual fragment logic.

    This function should be used by our internal functions that use fragments
    under-the-hood, so that fragment metrics are not tracked for those elements
    (note that the @gather_metrics annotation is only on the publicly exposed function)
    """

    from streamlit.runtime import freshness

    rerun_functions = tuple(rerun_on) if rerun_on is not None else ()
    rerun_bindings = tuple(
        binding
        for dependency in rerun_functions
        if (binding := freshness.get_cached_function_binding(dependency)) is not None
    )
    if len(rerun_bindings) != len(rerun_functions):
        raise StreamlitAPIException(
            "Every function in `rerun_on` must be decorated with "
            "`st.cache_data(freshness=...)`.",
            error_id="fragment-rerun-on-function-without-freshness",
        )

    if key is not None:
        from streamlit.elements.lib.utils import to_key
        from streamlit.runtime.state.common import require_valid_user_key

        key = to_key(key)
        require_valid_user_key(key)

    if key in _RESERVED_FRAGMENT_KEYS:
        raise StreamlitAPIException(
            f"`{key}` is a reserved name and cannot be used as a fragment key, "
            "because `st.rerun(scope=...)` reads it as a rerun level. Choose a "
            "different key for `@st.fragment(key=...)`.",
            error_id="fragment-reserved-key",
        )

    if func is None:
        # Support passing the params via function decorator
        def wrapper(f: F) -> F:
            return fragment(
                func=f,
                run_every=run_every,
                rerun_on=rerun_on,
                parallel=parallel,
                key=key,
            )

        return wrapper
    non_optional_func: F = func

    @wraps(non_optional_func)
    def wrap(*args: Any, **kwargs: Any) -> Any:
        from streamlit.delta_generator_singletons import context_dg_stack

        ctx = get_script_run_ctx()
        if ctx is None:
            return None

        parent_fragment_id_at_def = ThreadState.get().fragment_id

        cursors_snapshot = deepcopy(ctx.cursors)
        dg_stack_snapshot = deepcopy(context_dg_stack.get())
        identity = _make_fragment_identity(
            non_optional_func,
            delta_path=dg_stack_snapshot[-1]._get_delta_path_str(),
            additional_hash_info=additional_hash_info,
        )
        fragment_id = identity.fragment_id

        if key is not None and not ctx.shared.register_fragment_user_key(
            key, identity.definition_id
        ):
            raise StreamlitDuplicateElementKey(key)

        # We intentionally want to capture the active script hash here to ensure
        # that the fragment is associated with the correct script running.
        initialized_active_script_hash = ThreadState.get().active_script_hash

        def wrapped_fragment() -> Any:
            import streamlit as st

            # NOTE: We need to call get_script_run_ctx here again and can't just use the
            # value of ctx from above captured by the closure because subsequent
            # fragment runs will generally run in a new script run, thus we'll have a
            # new ctx.
            ctx = get_script_run_ctx(suppress_warning=True)
            if ctx is None:  # pragma: no cover - defensive
                raise RuntimeError("ctx is None. This should never happen.")

            # True only when the ScriptRunner invokes this fragment directly as a
            # queued top-level rerun. ``fragment_id is None`` distinguishes that
            # from an inline call via ``wrap`` from an enclosing fragment, which
            # matters when a parent and its own descendant are both queued: the
            # descendant's id is still in ``fragment_ids_this_run`` while the
            # parent runs it inline, so queue membership alone is not enough.
            is_queued_toplevel_rerun = bool(
                ctx.fragment_ids_this_run
                and fragment_id in ctx.fragment_ids_this_run
                and ThreadState.get().fragment_id is None
            )

            if is_queued_toplevel_rerun:
                # Restore ctx.cursors and dg_stack to the snapshots taken when
                # this fragment was declared. Nested fragments called via ``wrap``
                # from an already-rerunning parent must keep the parent's
                # already-advanced cursor state instead; replacing the dg_stack
                # with deep copies would sever their writes from the enclosing
                # scope, making sibling nested fragments compute colliding
                # fragment ids and overwrite each other's deltas (see #12514).
                ctx.cursors = deepcopy(cursors_snapshot)
                context_dg_stack.set(deepcopy(dg_stack_snapshot))

            if ctx.fragment_ids_this_run:
                # Wrapper bookkeeping runs for every fragment executing during a
                # fragment rerun, including nested ones reached via ``wrap``:
                # their outside-container wrappers still need their cursors reset
                # so writes overwrite in place rather than accumulate.
                #
                # Evict wrappers whose outside containers will be rebuilt by this
                # fragment, then re-emit and reset the surviving wrappers. Order
                # matters: eviction must happen first so we don't re-emit a wrapper
                # that's about to be replaced.
                ctx.fragment_storage.evict_outside_wrappers_created_by(fragment_id)
                _reset_outside_wrappers(ctx.fragment_storage, fragment_id)

            # Always add the fragment id to new_fragment_ids. For full app runs
            # we need to add them anyways and for fragment runs we add them
            # in case the to-be-executed fragment id was cleared from the storage
            # by the full app run.
            ctx.shared.new_fragment_ids.check_and_add(fragment_id)
            # Pin the active script hash to the value captured at fragment
            # definition (consistent widget IDs across reruns). Computed
            # above ThreadState.scoped() so the comparison isn't coupled
            # to scoped()'s field semantics.
            active_hash_context = (
                ctx.run_with_active_hash(initialized_active_script_hash)
                if initialized_active_script_hash
                != ThreadState.get().active_script_hash
                else contextlib.nullcontext()
            )

            ts = ThreadState.get()
            skip_container = ts.pre_allocated_container_fragment_id == fragment_id
            if skip_container:
                ThreadState.update(pre_allocated_container_fragment_id=None)

            # Set delta_path initial value to None. When the fragment container
            # is established below, this will be initialized with the fragment's
            # delta path. Without this, we would inherit the delta path from the
            # parent scope.
            with ThreadState.scoped(
                fragment_id=fragment_id,
                delta_path=None,
                run_location=RunLocation.FRAGMENT,
            ):
                freshness.begin_fragment_run(ctx.session_id, fragment_id)
                for binding in rerun_bindings:
                    freshness.register_fragment_dependency(binding, fragment_id)
                result = None
                with active_hash_context:
                    container_ctx = (
                        contextlib.nullcontext() if skip_container else st.container()
                    )
                    with container_ctx:
                        try:
                            # use dg_stack instead of active_dg to have correct copy
                            # during execution (otherwise we can run into concurrency
                            # issues with multiple fragments). Use dg_stack because we
                            # just entered a container and [:-1] of the delta path
                            # because thats the prefix of the fragment,
                            # e.g. [0, 3, 0] -> [0, 3].
                            # All fragment elements start with [0, 3].
                            active_dg = context_dg_stack.get()[-1]
                            ThreadState.update(
                                delta_path=tuple(
                                    (
                                        active_dg._cursor.delta_path
                                        if active_dg._cursor
                                        else []
                                    )[:-1]
                                )
                            )
                            result = non_optional_func(*args, **kwargs)
                        except (
                            RerunException,
                            StopException,
                        ):
                            # The wrapped_fragment function is executed
                            # inside of a exec_func_with_error_handling call, so
                            # there is a correct handler for these exceptions.
                            raise
                        except Exception as e:
                            handle_user_script_exception(e, ctx.on_script_error)
                            # Raise FragmentHandledException to signal that the error
                            # was already handled and flags should be set accordingly
                            raise FragmentHandledException(e)
                    return result

        ctx.fragment_storage.register(
            fragment_id,
            wrapped_fragment,
            parent_fragment_id=parent_fragment_id_at_def,
            target_key=key,
            lifetime=lifetime,
        )

        if run_every:
            msg = ForwardMsg()
            msg.auto_rerun.interval = time_to_seconds(run_every)
            msg.auto_rerun.fragment_id = fragment_id
            ctx.enqueue(msg)

        if parallel and not ctx.fragment_ids_this_run:
            if env_util.IS_EMSCRIPTEN:
                # Emscripten (Pyodide) can't start the coordinator's worker
                # threads, so the fragment runs inline. As on a worker, it
                # returns None, and an error it already rendered doesn't stop
                # the rest of the run.
                with contextlib.suppress(FragmentHandledException):
                    wrapped_fragment()
            else:
                _dispatch_parallel_fragment(ctx, fragment_id, wrapped_fragment)
            return None
        return wrapped_fragment()

    with contextlib.suppress(AttributeError, NameError):
        # Make this a well-behaved decorator by preserving important function
        # attributes.
        # NameError: Python 3.14 PEP 649 deferred annotation evaluation can raise
        # NameError for TYPE_CHECKING-only imports in inspect.signature()
        wrap.__dict__.update(non_optional_func.__dict__)
        wrap.__signature__ = inspect.signature(non_optional_func)  # type: ignore

    return wrap


@overload
def fragment(
    func: F,
    *,
    run_every: int | float | timedelta | str | None = None,
    rerun_on: Sequence[Callable[..., Any]] | None = None,
    parallel: bool = False,
    key: str | int | None = None,
) -> F: ...


# Support being able to pass parameters to this decorator (that is, being able to write
# `@fragment(run_every=5.0)`).
@overload
def fragment(
    func: None = None,
    *,
    run_every: int | float | timedelta | str | None = None,
    rerun_on: Sequence[Callable[..., Any]] | None = None,
    parallel: bool = False,
    key: str | int | None = None,
) -> Callable[[F], F]: ...


@gather_metrics("fragment")
def fragment(
    func: F | None = None,
    *,
    run_every: int | float | timedelta | str | None = None,
    rerun_on: Sequence[Callable[..., Any]] | None = None,
    parallel: bool = False,
    key: str | int | None = None,
) -> Callable[[F], F] | F:
    """Decorator to turn a function into a fragment which can rerun independently\
    of the full app.

    When a user interacts with an input widget created inside a fragment,
    Streamlit only reruns the fragment instead of the full app. If
    ``run_every`` is set, Streamlit will also rerun the fragment at the
    specified interval while the session is active, even if the user is not
    interacting with your app. If ``rerun_on`` lists freshness-enabled cached
    functions, Streamlit reruns the fragment when their data changes.

    To trigger an app rerun from inside a fragment, call ``st.rerun()``
    directly. To trigger a fragment rerun from within itself, call
    ``st.rerun(scope="fragment")``. Any values from the fragment that need to
    be accessed from the wider app should generally be stored in Session State.

    When Streamlit element commands are called directly in a fragment, the
    elements are cleared and redrawn on each fragment rerun, just like all
    elements are redrawn on each app rerun. The rest of the app is persisted
    during a fragment rerun.

    A fragment can also write elements and widgets into a container created
    outside of it, including directly to ``st.sidebar`` or ``st.bottom``. The
    fragment's writes to that outside container are cleared and redrawn in
    place on each fragment rerun, while content written to the same container
    outside of the fragment keeps its position and is unaffected. Interacting
    with a widget that a fragment rendered into an outside container reruns the
    writing fragment, not the full app.

    To populate an outside container from a fragment, the container must first
    receive at least one write during the initial full app run. Parallel
    fragments (``parallel=True``) cannot write to outside containers at all,
    including ``st.sidebar`` and ``st.bottom``.

    Fragment code can interact with Session State, imported modules, and
    other Streamlit elements created outside the fragment. Note that these
    interactions are additive across multiple fragment reruns. You are
    responsible for handling any side effects of that behavior.

    Parameters
    ----------
    func: callable
        The function to turn into a fragment.

    run_every: int, float, timedelta, str, or None
        The time interval between automatic fragment reruns. This can be one of
        the following:

            - ``None`` (default).
            - An ``int`` or ``float`` specifying the interval in seconds.
            - A string specifying the time in a format supported by `Pandas'
              Timedelta constructor <https://pandas.pydata.org/docs/reference/api/pandas.Timedelta.html>`_,
              e.g. ``"1D"``, ``"1.5 days"``, or ``"1h23s"``.
            - A ``timedelta`` object from `Python's built-in datetime library
              <https://docs.python.org/3/library/datetime.html#timedelta-objects>`_,
              e.g. ``timedelta(days=1)``.

        If ``run_every`` is ``None``, the fragment will only rerun from
        user-triggered events.

    rerun_on : sequence of callable or None
        Freshness-enabled cached functions whose data should rerun this fragment
        when it changes. Every function in the sequence must be decorated with
        ``@st.cache_data(freshness=...)``.

        For each freshness-enabled function, Streamlit reruns the whole app
        unless at least one currently rendered fragment lists the function. If
        one or more fragments list it, Streamlit reruns all those fragments and
        doesn't rerun the rest of the app. Therefore, only list a function when
        every part of the page that reads it is inside a listed fragment.
        In development mode, Streamlit warns about reads outside the listed
        fragments because that content won't update when the data changes.

    parallel : bool
        Whether to execute the fragment in parallel during full app reruns.
        If ``True``, the fragment is dispatched to a thread pool and may execute
        concurrently with other parallel fragments and the rest of the app script.
        If ``False`` (default), the fragment executes inline on the main thread.

        Parallel fragments are useful for independent, slow operations that
        should not block overall app throughput. Full app reruns may overlap
        several parallel fragments with the main script; reruns confined to a
        single fragment (such as those triggered after widget interactions)
        remain sequential so state updates stay deterministic.

        During the initial parallel run, some Streamlit commands are
        restricted because they are not safe to call from concurrent
        threads. These include ``st.dialog`` and ``st.switch_page``.
        Those commands work normally during sequential fragment reruns
        (e.g., after a widget interaction).

        Writing to containers created outside the fragment, including
        ``st.sidebar`` and ``st.bottom``, is not supported in a
        parallel fragment on the initial parallel run or a later
        fragment rerun.

        .. warning::

            Fragments dispatched in parallel can run concurrently. Avoid
            unsynchronized mutations of shared mutable resources across fragments
            unless you coordinate access explicitly.

    key : str, int, or None
        An optional name for the fragment. If this is ``None`` (default),
        the fragment cannot be targeted by ``st.rerun``. When set, a widget
        callback can rerun this fragment with ``st.rerun("<key>")``.
        Each fragment function rendered in a run must use a unique key;
        multiple call sites of the same function share that key and rerun
        together. An ``int`` key is normalized to its string representation.

        A fragment key must be unique among the fragments that render in a
        single run, just like a widget ``key``. The names ``"app"`` and
        ``"fragment"`` are reserved and cannot be used as fragment keys.

    Examples
    --------
    The following example demonstrates basic usage of
    ``@st.fragment``. As an analogy, "inflating balloons" is a slow process that happens
    outside of the fragment. "Releasing balloons" is a quick process that happens inside
    of the fragment.

    >>> import streamlit as st
    >>> import time
    >>>
    >>> @st.fragment
    >>> def release_the_balloons():
    >>>     st.button("Release the balloons", help="Fragment rerun")
    >>>     st.balloons()
    >>>
    >>> with st.spinner("Inflating balloons..."):
    >>>     time.sleep(5)
    >>> release_the_balloons()
    >>> st.button("Inflate more balloons", help="Full rerun")

    .. output::
        https://doc-fragment-balloons.streamlit.app/
        height: 220px

    This next example demonstrates how elements both inside and outside of a
    fragment update with each app or fragment rerun. In this app, clicking
    "Rerun full app" will increment both counters and update all values
    displayed in the app. In contrast, clicking "Rerun fragment" will only
    increment the counter within the fragment. In this case, the ``st.write``
    command inside the fragment will update the app's frontend, but the two
    ``st.write`` commands outside the fragment will not update the frontend.

    >>> import streamlit as st
    >>>
    >>> if "app_runs" not in st.session_state:
    >>>     st.session_state.app_runs = 0
    >>>     st.session_state.fragment_runs = 0
    >>>
    >>> @st.fragment
    >>> def my_fragment():
    >>>     st.session_state.fragment_runs += 1
    >>>     st.button("Rerun fragment")
    >>>     st.write(f"Fragment says it ran {st.session_state.fragment_runs} times.")
    >>>
    >>> st.session_state.app_runs += 1
    >>> my_fragment()
    >>> st.button("Rerun full app")
    >>> st.write(f"Full app says it ran {st.session_state.app_runs} times.")
    >>> st.write(f"Full app sees that fragment ran {st.session_state.fragment_runs} times.")

    .. output::
        https://doc-fragment.streamlit.app/
        height: 400px

    You can also trigger an app rerun from inside a fragment by calling
    ``st.rerun``.

    >>> import streamlit as st
    >>>
    >>> if "clicks" not in st.session_state:
    >>>     st.session_state.clicks = 0
    >>>
    >>> @st.fragment
    >>> def count_to_five():
    >>>     if st.button("Plus one!"):
    >>>         st.session_state.clicks += 1
    >>>         if st.session_state.clicks % 5 == 0:
    >>>             st.rerun()
    >>>     return
    >>>
    >>> count_to_five()
    >>> st.header(f"Multiples of five clicks: {st.session_state.clicks // 5}")
    >>>
    >>> if st.button("Check click count"):
    >>>     st.toast(f"## Total clicks: {st.session_state.clicks}")

    .. output::
        https://doc-fragment-rerun.streamlit.app/
        height: 400px

    Use ``key`` to let a widget callback outside the fragment trigger a
    fragment-only rerun:

    >>> import streamlit as st
    >>>
    >>> @st.fragment(key="charts")
    >>> def show_charts():
    >>>     st.write(f"Data: {st.session_state.get('filter', 'all')}")
    >>>
    >>> show_charts()
    >>> st.selectbox(
    >>>     "Filter",
    >>>     ["all", "recent"],
    >>>     key="filter",
    >>>     on_change=lambda: st.rerun("charts"),
    >>> )

    """
    return _fragment(
        func,
        run_every=run_every,
        rerun_on=rerun_on,
        parallel=parallel,
        key=key,
    )


def _prepare_dg_stack_for_worker(
    dg_stack: tuple[DeltaGenerator, ...],
) -> tuple[DeltaGenerator, ...]:
    """Deep-copy the DG stack for dispatch to a parallel worker thread.

    The deepcopy creates independent cursor state (separate _index, parent_path,
    etc.) so the worker doesn't race with the main thread. Each worker operates
    in its own cursor space within a pre-allocated container.
    """
    return deepcopy(dg_stack)


def _dispatch_parallel_fragment(
    ctx: ScriptRunContext,
    fragment_id: str,
    wrapped_fragment: Callable[[], Any],
) -> None:
    """Dispatch a parallel fragment to the coordinator's thread pool.

    Pre-allocates the fragment's container on the main thread (so the frontend
    sees the container delta immediately), then submits the fragment body to
    run on a worker thread.

    The coordinator's submit() handles context propagation: the caller passes
    ctx explicitly and submit() captures copy_context() at submit time, and the
    worker runs inside captured.run() with _scoped_ctx_attach().
    """
    import streamlit as st
    from streamlit.delta_generator_singletons import context_dg_stack

    coordinator = ctx.parallel_coordinator
    if coordinator is None:  # pragma: no cover - defensive
        _LOGGER.warning(
            "Parallel coordinator not available for fragment %s, skipping dispatch",
            fragment_id,
        )
        return

    with st.container():
        dg_stack_with_container = _prepare_dg_stack_for_worker(context_dg_stack.get())

    coordinator.submit(
        _run_parallel_fragment,
        ctx,
        fragment_id,
        wrapped_fragment,
        dg_stack_with_container,
    )


def _run_parallel_fragment(
    fragment_id: str,
    wrapped_fragment: Callable[[], Any],
    dg_stack_snapshot: tuple[DeltaGenerator, ...],
) -> None:
    """Worker entry point for parallel fragment execution.

    Runs inside the coordinator's context propagation boundary (copy_context +
    _scoped_ctx_attach). Sets up the skip signal for container pre-allocation
    and handles control flow exceptions.
    """
    from streamlit.delta_generator_singletons import context_dg_stack

    ctx = get_script_run_ctx(suppress_warning=True)
    if ctx is None:  # pragma: no cover - defensive
        return

    context_dg_stack.set(dg_stack_snapshot)
    ThreadState.update(
        pre_allocated_container_fragment_id=fragment_id,
        is_parallel_worker=True,
        # Workers are a new nesting stack. Clear a flag copied from an
        # in-flight parent command so it cannot suppress this worker's
        # top-level commands.
        command_tracking_deactivated=False,
        in_listed_command=False,
    )

    coordinator = ctx.parallel_coordinator
    if coordinator is None:  # pragma: no cover - defensive
        return

    with contextlib.ExitStack() as stack:
        if ctx.gather_usage_stats:
            try:
                stack.enter_context(ctx.shared.parallel_fragments.recording_run())
            except Exception as ex:
                # Telemetry must never stop the fragment from running.
                _LOGGER.debug("Failed to record a parallel fragment run", exc_info=ex)
        try:
            wrapped_fragment()
        except RerunException as e:
            coordinator.request_rerun(e)
        except StopException:
            coordinator.request_stop()
        except FragmentHandledException:
            # This exception indicates fragment-level handling already occurred.
            # Intentionally swallow it at the worker boundary.
            return
        except Exception:  # pragma: no cover - defensive
            _LOGGER.exception("Uncaught exception in parallel fragment worker")
