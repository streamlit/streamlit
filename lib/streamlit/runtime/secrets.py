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

import os
import threading
from collections.abc import ItemsView, Iterator, KeysView, Mapping, ValuesView
from copy import deepcopy
from typing import (
    Any,
    Final,
    Never,
    NoReturn,
)

import streamlit.watcher.path_watcher
from streamlit import config, runtime
from streamlit.errors import StreamlitMaxRetriesError, StreamlitSecretNotFoundError
from streamlit.logger import get_logger
from streamlit.signal_util import Signal

_LOGGER: Final = get_logger(__name__)

# Type alias for programmatic secrets values.
# Supported types: str, int, float, bool, lists, and nested dicts.
SecretsValue = (
    str | int | float | bool | list["SecretsValue"] | dict[str, "SecretsValue"]
)

# Allowed scalar types for secrets values
_ALLOWED_SCALAR_TYPES: Final[frozenset[type]] = frozenset({str, int, float, bool})


def _validate_secrets_value(value: Any, path: str = "") -> None:
    """Validate that a secrets value has an allowed type.

    Parameters
    ----------
    value
        The value to validate.
    path
        The path to this value (for error messages). Dict keys use dotted
        notation (e.g. ``outer.inner``) and list elements use bracket indexing
        (e.g. ``outer.inner[2]``).

    Raises
    ------
    TypeError
        If the value has an unsupported type.
    """
    if isinstance(value, dict):
        for key, nested_value in value.items():
            if not isinstance(key, str):
                key_path = f"in '{path}'" if path else "at top level"
                raise TypeError(
                    f"Dictionary keys in secrets must be strings, "
                    f"got {type(key).__name__!r} {key_path}."
                )
            nested_path = f"{path}.{key}" if path else key
            _validate_secrets_value(nested_value, nested_path)
    elif isinstance(value, list):
        for index, nested_value in enumerate(value):
            nested_path = f"{path}[{index}]" if path else f"[{index}]"
            _validate_secrets_value(nested_value, nested_path)
    # Use type() instead of isinstance() because bool is a subclass of int,
    # and we need to distinguish them for os.environ promotion (bool excluded).
    elif type(value) not in _ALLOWED_SCALAR_TYPES:
        type_name = type(value).__name__
        path_info = f" at '{path}'" if path else ""
        raise TypeError(
            f"Unsupported type '{type_name}'{path_info} in secrets. "
            f"Allowed types are: str, int, float, bool, lists, and nested dicts."
        )


def _convert_to_dict(obj: Mapping[str, Any] | AttrDict) -> dict[str, Any]:
    """Convert Mapping or AttrDict objects to dictionaries."""
    if isinstance(obj, AttrDict):
        return obj.to_dict()
    return {k: v.to_dict() if isinstance(v, AttrDict) else v for k, v in obj.items()}


_MISSING_ENTRY_HINT: Final = (
    "Did you forget to add it to secrets.toml, mount it to secret directory, or the app settings "
    "on Streamlit Cloud? More info: "
    "https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management"
)


def _is_kubelet_entry(name: str) -> bool:
    """Whether a name is one kubelet reserves in secret volumes.

    Kubelet keeps a volume's data in ``..data`` and ``..<timestamp>`` entries.
    Kubernetes rejects keys and paths starting with ``..``, so these never hold
    user secrets, unlike single-dot names such as ``.dockerconfigjson``.
    """
    return name.startswith("..")


def _missing_attr_error_message(attr_name: str) -> str:
    return f'st.secrets has no attribute "{attr_name}". {_MISSING_ENTRY_HINT}'


def _missing_key_error_message(key: str) -> str:
    return f'st.secrets has no key "{key}". {_MISSING_ENTRY_HINT}'


class AttrDict(Mapping[str, Any]):
    """We use AttrDict to wrap up dictionary values from secrets
    to provide dot access to nested secrets.
    """

    __nested_secrets__: dict[str, Any]

    def __init__(self, value: Mapping[str, Any]) -> None:
        self.__dict__["__nested_secrets__"] = dict(value)

    @staticmethod
    def _maybe_wrap_in_attr_dict(value: Any) -> Any:
        if not isinstance(value, Mapping):
            return value
        return AttrDict(value)

    def __len__(self) -> int:
        return len(self.__nested_secrets__)

    def __iter__(self) -> Iterator[str]:
        return iter(self.__nested_secrets__)

    def __getitem__(self, key: str) -> Any:
        try:
            value = self.__nested_secrets__[key]
            return self._maybe_wrap_in_attr_dict(value)
        except KeyError:
            raise KeyError(_missing_key_error_message(key))

    def __getattr__(self, attr_name: str) -> Any:
        try:
            value = self.__nested_secrets__[attr_name]
            return self._maybe_wrap_in_attr_dict(value)
        except KeyError:
            raise AttributeError(_missing_attr_error_message(attr_name))

    def __repr__(self) -> str:
        return repr(self.__nested_secrets__)

    # ``Never`` makes writes and deletion a type error. These methods always raise.
    def __setitem__(self, key: str, value: Never) -> NoReturn:
        raise TypeError("Secrets does not support item assignment.")

    def __setattr__(self, key: str, value: Never) -> NoReturn:
        raise TypeError("Secrets does not support attribute assignment.")

    def __delitem__(self, key: Never) -> NoReturn:
        raise TypeError("Secrets does not support item deletion.")

    def to_dict(self) -> dict[str, Any]:
        return deepcopy(self.__nested_secrets__)


class Secrets(Mapping[str, Any]):
    """A dict-like class that stores secrets.
    Parses secrets.toml on-demand. Cannot be externally mutated.

    Safe to use from multiple threads.
    """

    def __init__(self) -> None:
        # Our secrets dict.
        self._secrets: Mapping[str, Any] | None = None
        self._lock: threading.RLock = threading.RLock()
        self._file_watchers_installed: bool = False
        # Secret files inside secrets directories that already have a watcher.
        self._watched_directory_secret_files: set[str] = set()
        # Store programmatic secrets separately so they survive file-change reloads
        self._programmatic_secrets: Mapping[str, SecretsValue] | None = None

        # Fires when a `secrets.toml` file has changed.
        self.file_change_listener: Signal = Signal()

    def load_if_toml_exists(self) -> bool:
        """Load secrets.toml files from disk if they exist.

        Returns True if a secrets.toml file was successfully parsed. Returns
        False when no secrets file is present, or when a configured path
        cannot be loaded (parse error, invalid path, or a directory entry
        that is not a folder). Callers use this as a boolean availability
        probe and must not rely on it to raise.

        Thread-safe.
        """
        try:
            self._parse()

            return True
        except StreamlitSecretNotFoundError:
            # Treat missing and unloadable secrets alike; startup logs load
            # errors separately.
            return False

    def _reset(self) -> None:
        """Clear the secrets dictionary and remove any secrets that were
        added to os.environ.

        Thread-safe.
        """
        with self._lock:
            if self._secrets is None:
                return

            for k, v in self._secrets.items():
                self._maybe_delete_environment_variable(k, v)
            self._secrets = None  # ty: ignore[invalid-assignment]

    def _parse_toml_file(self, path: str) -> tuple[Mapping[str, Any], bool]:
        """Parse a TOML file and return the secrets as a dictionary."""
        secrets = {}
        found_secrets_file = False

        try:
            with open(path, encoding="utf-8") as f:
                secrets_file_str = f.read()

            found_secrets_file = True
        except FileNotFoundError:
            # the default config for secrets contains two paths. It's likely one of will not have secrets file.
            return {}, False

        import tomllib

        try:
            secrets.update(tomllib.loads(secrets_file_str))
        except (TypeError, tomllib.TOMLDecodeError) as ex:
            raise StreamlitSecretNotFoundError(
                "Error parsing secrets file at {path}: {error}",
                path=path,
                error=str(ex),
                error_id="failed-parsing-secrets-file",
            ) from ex

        return secrets, found_secrets_file

    def _parse_directory(self, path: str) -> tuple[Mapping[str, Any], bool]:
        """Parse a directory for secrets. Directory style can be used to support Kubernetes secrets that are
        mounted to folders.

        Example structure:
        - top_level_secret_folder
            - user_pass_secret (folder)
                - username (file), content: myuser
                - password (file), content: mypassword
            - my_plain_secret (folder)
                - regular_secret (file), content: mysecret

        See: https://kubernetes.io/docs/tasks/inject-data-application/distribute-credentials-secure/#create-a-pod-that-has-access-to-the-secret-data-through-a-volume
        And: https://docs.snowflake.com/en/developer-guide/snowpark-container-services/additional-considerations-services-jobs#passing-secrets-in-local-container-files

        Entries whose names start with ``..`` are skipped. Kubernetes keeps the
        data of a secret volume in ``..data`` and ``..<timestamp>`` entries next
        to the key links.
        """
        secrets: dict[str, Any] = {}
        found_secrets_file = False

        for dirname in os.listdir(path):
            if _is_kubelet_entry(dirname):
                continue
            sub_folder_path = os.path.join(path, dirname)
            if not os.path.isdir(sub_folder_path):
                raise StreamlitSecretNotFoundError(
                    "{sub_folder_path} is not a folder. "
                    "To use directory based secrets, mount every secret in a subfolder under the secret directory",
                    sub_folder_path=sub_folder_path,
                    error_id="secrets-directory-entry-not-folder",
                )
            sub_secrets = {}

            for filename in os.listdir(sub_folder_path):
                if _is_kubelet_entry(filename):
                    continue
                file_path = os.path.join(sub_folder_path, filename)

                # ignore folders
                if os.path.isdir(file_path):
                    continue

                with open(file_path, encoding="utf-8") as f:
                    sub_secrets[filename] = f.read().strip()
                    found_secrets_file = True

            if len(sub_secrets) == 1:
                # if there's just one file, collapse it so it's directly under `dirname`
                secrets[dirname] = sub_secrets[next(iter(sub_secrets.keys()))]
            else:
                secrets[dirname] = sub_secrets

        return secrets, found_secrets_file

    def _parse_file_path(self, path: str) -> tuple[Mapping[str, Any], bool]:
        if path.endswith(".toml"):
            return self._parse_toml_file(path)

        if os.path.isdir(path):
            return self._parse_directory(path)

        raise StreamlitSecretNotFoundError(
            "Invalid secrets path: {path}: path is not a .toml file or a directory",
            path=path,
            error_id="invalid-secrets-path",
        )

    def _parse(self) -> Mapping[str, Any]:
        """Parse our secrets.toml files if they're not already parsed.
        This function is safe to call from multiple threads.

        Raises
        ------
        StreamlitSecretNotFoundError
            Raised when no secrets file exists, or when a configured path
            cannot be loaded (parse error, invalid path, or a directory
            entry that is not a folder).

        """
        # Avoid taking a lock for the common case where secrets are already
        # loaded.
        secrets = self._secrets
        if secrets is not None:
            return secrets

        with self._lock:
            if self._secrets is not None:
                return self._secrets

            secrets = {}

            file_paths = config.get_option("secrets.files")
            found_secrets_file = False
            for path in file_paths:
                path_secrets, found_secrets_file_in_path = self._parse_file_path(path)
                found_secrets_file = found_secrets_file or found_secrets_file_in_path
                secrets.update(path_secrets)

            if not found_secrets_file:
                raise StreamlitSecretNotFoundError(
                    "No secrets found. Valid paths for a secrets.toml file or secret directories are: {file_paths}",
                    file_paths=", ".join(file_paths),
                    error_id="no-secrets-found",
                )

            for k, v in secrets.items():
                self._maybe_set_environment_variable(k, v)

            self._secrets = secrets  # ty: ignore[invalid-assignment]
            self._maybe_install_file_watchers()

            return self._secrets

    def to_dict(self) -> dict[str, Any]:
        """Converts the secrets store into a nested dictionary, where nested AttrDict objects are
        also converted into dictionaries.
        """
        secrets = self._parse()
        return _convert_to_dict(secrets)

    def merge_programmatic_secrets(
        self, programmatic_secrets: Mapping[str, SecretsValue]
    ) -> None:
        """Merge programmatic secrets into the secrets store.

        Programmatic secrets are shallow-merged with file-based secrets at the
        top level: entire top-level keys are replaced, not individual nested keys.

        Parameters
        ----------
        programmatic_secrets
            A dictionary of secrets to merge. Supported value types are:
            ``str``, ``int``, ``float``, ``bool``, ``list``, and nested ``dict``.
            Lists and dicts are validated recursively, so their elements must
            themselves be supported secrets types.

        Raises
        ------
        TypeError
            If any value in the dictionary has an unsupported type.

        Notes
        -----
        This method is intended to be called once during application startup,
        after file-based secrets have been loaded. It is thread-safe.

        Top-level ``str``, ``int``, and ``float`` values are promoted to
        ``os.environ`` (as strings), matching the behavior of file-based secrets.
        """
        # Validate all keys are strings and values have allowed types
        _validate_secrets_value(dict(programmatic_secrets))

        with self._lock:
            # Store programmatic secrets so they survive file-change reloads
            self._programmatic_secrets = programmatic_secrets  # ty: ignore[invalid-assignment]
            self._apply_programmatic_secrets(programmatic_secrets)

    def _apply_programmatic_secrets(
        self, programmatic_secrets: Mapping[str, SecretsValue]
    ) -> None:
        """Apply programmatic secrets to the secrets store.

        This is an internal helper that merges the given programmatic secrets
        into `self._secrets`. It does NOT store them in `_programmatic_secrets`
        (that is the caller's responsibility).

        Must be called with `self._lock` held.
        """
        # Create a mutable copy of current secrets
        current_secrets: dict[str, Any] = (
            dict(self._secrets) if self._secrets is not None else {}
        )

        for key, value in programmatic_secrets.items():
            # Remove old environment variable if the key existed
            if key in current_secrets:
                self._maybe_delete_environment_variable(key, current_secrets[key])

            # Shallow-merge: replace entire top-level key (deep copy to prevent
            # external mutation)
            current_secrets[key] = deepcopy(value)

            # Promote to os.environ if appropriate
            self._maybe_set_environment_variable(key, value)

        self._secrets = current_secrets  # ty: ignore[invalid-assignment]

    @staticmethod
    def _maybe_set_environment_variable(k: Any, v: Any) -> None:
        """Add the given key/value pair to os.environ if the value
        is a string, int, or float.
        """
        value_type = type(v)
        if value_type in {str, int, float}:
            os.environ[k] = str(v)

    @staticmethod
    def _maybe_delete_environment_variable(k: Any, v: Any) -> None:
        """Remove the given key/value pair from os.environ if the value
        is a string, int, or float.
        """
        value_type = type(v)
        # Compare with str(v) since os.environ values are always strings
        if value_type in {str, int, float} and os.environ.get(k) == str(v):
            del os.environ[k]

    def _maybe_install_file_watchers(self) -> None:
        with self._lock:
            if self._file_watchers_installed:
                return

            file_paths = config.get_option("secrets.files")
            for path in file_paths:
                try:
                    if path.endswith(".toml"):
                        streamlit.watcher.path_watcher.watch_file(
                            path,
                            self._on_secrets_changed,
                            watcher_type="poll",
                        )
                    else:
                        # The directory watcher only sees secrets being added or
                        # removed; value changes are caught by the file watchers.
                        streamlit.watcher.path_watcher.watch_dir(
                            path,
                            self._on_secrets_changed,
                            watcher_type="poll",
                        )
                        self._watch_directory_secret_files(path)
                except (StreamlitMaxRetriesError, FileNotFoundError):
                    # A user may only have one secrets.toml file defined, so we'd expect
                    # exceptions to be raised here when attempting to install a
                    # watcher on the nonexistent ones.
                    pass

            # We set file_watchers_installed to True even if the installation attempt
            # failed to avoid repeatedly trying to install it.
            self._file_watchers_installed = True  # ty: ignore[invalid-assignment]

    def _watch_directory_secret_files(self, path: str) -> None:
        """Watch every secret file of a secrets directory for value changes.

        Platforms that rotate mounted secrets (Kubernetes, Snowpark Container
        Services) replace the files inside each secret folder, which changes
        neither the names nor the modification time of the secrets directory
        itself. A polling file watcher compares the file's modification time
        and then its content, so it fires only when a value actually changes.

        Must be called with `self._lock` held.
        """
        for dirname in os.listdir(path):
            sub_folder_path = os.path.join(path, dirname)
            if _is_kubelet_entry(dirname) or not os.path.isdir(sub_folder_path):
                continue
            for filename in os.listdir(sub_folder_path):
                file_path = os.path.join(sub_folder_path, filename)
                if (
                    _is_kubelet_entry(filename)
                    or not os.path.isfile(file_path)
                    or file_path in self._watched_directory_secret_files
                ):
                    continue
                try:
                    # allow_nonexistent: a missing file is a change, not an
                    # error. The watcher reloads when the file is removed and
                    # keeps polling, so it also sees the file come back.
                    streamlit.watcher.path_watcher.watch_file(
                        file_path,
                        self._on_secrets_changed,
                        watcher_type="poll",
                        allow_nonexistent=True,
                    )
                except (StreamlitMaxRetriesError, FileNotFoundError):
                    # The file exists but cannot be read. Raising would stop the
                    # watcher whose reload is installing this one.
                    continue
                self._watched_directory_secret_files.add(file_path)

    def _on_secrets_changed(self, changed_file_path: str) -> None:
        with self._lock:
            _LOGGER.debug("Secret path %s changed, reloading", changed_file_path)
            previous_secrets = self._secrets
            self._reset()
            try:
                self._parse()
            except (StreamlitSecretNotFoundError, OSError) as ex:
                # Raising here would stop the watcher that called us, so the
                # secrets could not recover. The next access parses again and
                # raises this error to the app.
                _LOGGER.warning(
                    "Could not reload secrets after %s changed: %s",
                    changed_file_path,
                    ex,
                )
                return
            # Re-apply programmatic secrets so they survive file-change reloads
            if self._programmatic_secrets:
                self._apply_programmatic_secrets(self._programmatic_secrets)
            # Watch the files of any secret folder that was added since.
            if self._file_watchers_installed:
                try:
                    for path in config.get_option("secrets.files"):
                        if not path.endswith(".toml") and os.path.isdir(path):
                            self._watch_directory_secret_files(path)
                except OSError as ex:
                    # Same as above: the secrets reloaded, and watchers that
                    # failed to install are retried on the next reload.
                    _LOGGER.warning(
                        "Could not watch new secret files after %s changed: %s",
                        changed_file_path,
                        ex,
                    )
            # Each file of a multi-field secret has its own watcher, so one
            # rotation reloads once per file. Only signal an actual change.
            if self._secrets == previous_secrets:
                return

        # Emit a signal to notify receivers that the `secrets.toml` file
        # has been changed.
        self.file_change_listener.send()

    def __getattr__(self, key: str) -> Any:
        """Return the value with the given key. If no such key
        exists, raise an AttributeError.

        Thread-safe.
        """
        try:
            value = self._parse()[key]
            if not isinstance(value, Mapping):
                return value
            return AttrDict(value)
        # We add FileNotFoundError since __getattr__ is expected to only raise
        # AttributeError and mocking utilities expect that contract.
        except (KeyError, FileNotFoundError):
            raise AttributeError(_missing_attr_error_message(key))

    def __getitem__(self, key: str) -> Any:
        """Return the value with the given key. If no such key
        exists, raise a KeyError.

        Thread-safe.
        """
        try:
            value = self._parse()[key]
            if not isinstance(value, Mapping):
                return value
            return AttrDict(value)
        except KeyError:
            raise KeyError(_missing_key_error_message(key))

    def __setitem__(self, key: str, value: Never) -> NoReturn:
        raise TypeError("Secrets does not support item assignment.")

    def __delitem__(self, key: Never) -> NoReturn:
        raise TypeError("Secrets does not support item deletion.")

    def __setattr__(self, key: str, value: Never) -> None:
        # Secret-name assignment is a type error. The allowlist below still
        # sets loader attributes at runtime; ty flags those writes.
        if key in {
            "_secrets",
            "_lock",
            "_file_watchers_installed",
            "_watched_directory_secret_files",
            "_programmatic_secrets",
            "file_change_listener",
            "load_if_toml_exists",
        }:
            super().__setattr__(key, value)
        else:
            raise TypeError("Secrets does not support attribute assignment.")

    def __repr__(self) -> str:
        # If the runtime is NOT initialized, it is a method call outside
        # the streamlit app, so we avoid reading the secrets file as it may not exist.
        # If the runtime is initialized, display the contents of the file and
        # the file must already exist.
        """A string representation of the contents of the dict. Thread-safe."""
        if not runtime.exists():
            return f"{self.__class__.__name__}"
        return repr(self._parse())

    def __len__(self) -> int:
        """The number of entries in the dict. Thread-safe."""
        return len(self._parse())

    def has_key(self, k: str) -> bool:
        """True if the given key is in the dict. Thread-safe."""
        return k in self._parse()

    def keys(self) -> KeysView[str]:
        """A view of the keys in the dict. Thread-safe."""
        return self._parse().keys()

    def values(self) -> ValuesView[Any]:
        """A view of the values in the dict. Thread-safe."""
        return self._parse().values()

    def items(self) -> ItemsView[str, Any]:
        """A view of the key-value items in the dict. Thread-safe."""
        return self._parse().items()

    def __contains__(self, key: Any) -> bool:
        """True if the given key is in the dict. Thread-safe."""
        return key in self._parse()

    def __iter__(self) -> Iterator[str]:
        """An iterator over the keys in the dict. Thread-safe."""
        return iter(self._parse())


secrets_singleton: Final = Secrets()
