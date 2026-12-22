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

import importlib.metadata
from functools import partial
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from streamlit.components.v2 import component as component_api
from streamlit.components.v2.component_manager import BidiComponentManager
from streamlit.components.v2.manifest_scanner import ComponentConfig, ComponentManifest
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitComponentRegistryError,
    StreamlitInvalidParameterTypeError,
)
from streamlit.runtime import Runtime

if TYPE_CHECKING:
    from pathlib import Path


def _with_runtime_manager(manager):
    """Create a patcher for the Runtime to inject a mock component manager."""
    return patch.object(
        Runtime, "instance", return_value=MagicMock(bidi_component_registry=manager)
    )


def test_api_discovers_package_installed_after_startup(tmp_path: Path) -> None:
    """Resolve assets from a package that appears after the startup scan."""
    manager = BidiComponentManager()
    name = "streamlit-example.widgets.chart.bar"
    distributions = partial(importlib.metadata.distributions, path=[str(tmp_path)])

    with (
        patch.object(
            importlib.metadata, "distributions", wraps=distributions
        ) as lookup,
        patch.object(Runtime, "exists", return_value=True),
        _with_runtime_manager(manager),
    ):
        manager.discover_and_register_components(start_file_watching=False)

        with pytest.raises(StreamlitAPIException, match="must be declared"):
            component_api(name=name, js="index.js")

        package_root = tmp_path / "component_package"
        asset_root = package_root / "assets"
        asset_root.mkdir(parents=True)
        (asset_root / "index.js").write_text("export default function(){}")
        (asset_root / "style.css").write_text(".chart {}")
        (package_root / "pyproject.toml").write_text(
            """
[project]
name = "streamlit-example.widgets"
version = "0.0.1"

[[tool.streamlit.component.components]]
name = "chart.bar"
asset_dir = "assets"

[[tool.streamlit.component.components]]
name = "invalid"
asset_dir = "missing"

[[tool.streamlit.component.components]]
name = "inline"
"""
        )
        dist_info = tmp_path / "streamlit_example_widgets-0.0.1.dist-info"
        dist_info.mkdir()
        (dist_info / "METADATA").write_text(
            "Name: streamlit-example.widgets\nVersion: 0.0.1\n"
        )
        (dist_info / "RECORD").write_text("component_package/pyproject.toml,,\n")

        with pytest.raises(StreamlitAPIException, match="must be declared"):
            component_api(name="streamlit-example.widgets.other", js="index.js")
        with pytest.raises(StreamlitAPIException, match="must be declared"):
            component_api(name="streamlit_example_widgets.chart.bar", js="index.js")
        with pytest.raises(StreamlitAPIException, match="must be declared"):
            component_api(name="streamlit-example.widgets.inline", js="index.js")

        invalid_name = "streamlit-example.widgets.invalid"
        with pytest.raises(StreamlitComponentRegistryError, match="does not exist"):
            component_api(name=invalid_name, js="index.js")
        assert manager.get(invalid_name) is None
        assert manager.get_component_path(invalid_name) is None
        assert manager.get_metadata(invalid_name) is None

        lookup.reset_mock()
        component_api(name=name, js="index.js", css="style.css")
        lookup.assert_any_call(name="streamlit-example.widgets")
        assert all("name" in call.kwargs for call in lookup.call_args_list)

        definition = manager.get(name)
        assert definition is not None
        assert definition.js_url == "index.js"
        assert definition.css_url == "style.css"
        assert manager.get_component_path(name) == str(asset_root.resolve())

        lookup.reset_mock()
        component_api(name=name, js="index.js", css="style.css")
        lookup.assert_not_called()


def test_api_accepts_paths_inside_asset_dir(tmp_path: Path) -> None:
    """API should accept js/css paths that resolve inside manifest-declared asset_dir."""
    from streamlit.components.v2.component_manager import BidiComponentManager

    manager = BidiComponentManager()
    manager.clear()

    # Package with asset_dir
    package_root = tmp_path / "pkg"
    asset_dir = package_root / "assets"
    asset_dir.mkdir(parents=True)
    js_file = asset_dir / "index-abc.js"
    css_file = asset_dir / "index.css"
    js_file.write_text("export default function(){}")
    css_file.write_text(".x{}")

    manifest = ComponentManifest(
        name="pkg",
        version="0.0.1",
        components=[ComponentConfig(name="slider", asset_dir="assets")],
    )
    manager.register_from_manifest(manifest, package_root)

    # Sanity: asset root is registered
    assert manager.get_component_asset_root("pkg.slider") is not None
    with (
        patch.object(Runtime, "exists", return_value=True),
        _with_runtime_manager(manager),
    ):
        # Provide asset-dir-relative paths (relative to asset_dir root)
        comp = component_api(name="pkg.slider", js="index-abc.js", css="index.css")
    assert callable(comp)


def test_api_rejects_paths_outside_asset_dir(tmp_path: Path) -> None:
    """API should reject js/css paths outside the manifest asset_dir."""
    from streamlit.components.v2.component_manager import BidiComponentManager

    manager = BidiComponentManager()
    manager.clear()

    package_root = tmp_path / "pkg"
    asset_dir = package_root / "assets"
    asset_dir.mkdir(parents=True)
    outside_file = tmp_path / "outside.js"
    outside_file.write_text("export default function(){}")

    manifest = ComponentManifest(
        name="pkg",
        version="0.0.1",
        components=[ComponentConfig(name="slider", asset_dir="assets")],
    )
    manager.register_from_manifest(manifest, package_root)

    with (
        patch.object(Runtime, "exists", return_value=True),
        _with_runtime_manager(manager),
    ):
        with pytest.raises(StreamlitComponentRegistryError):
            component_api(name="pkg.slider", js=str(outside_file))


def test_api_glob_expands_to_single_file(tmp_path: Path) -> None:
    """API should expand globs inside asset_dir to exactly one file."""
    from streamlit.components.v2.component_manager import BidiComponentManager

    manager = BidiComponentManager()
    manager.clear()

    package_root = tmp_path / "pkg"
    asset_dir = package_root / "assets"
    asset_dir.mkdir(parents=True)
    (asset_dir / "index-1.js").write_text("export default function(){}")

    manifest = ComponentManifest(
        name="pkg",
        version="0.0.1",
        components=[ComponentConfig(name="slider", asset_dir="assets")],
    )
    manager.register_from_manifest(manifest, package_root)

    with (
        patch.object(Runtime, "exists", return_value=True),
        _with_runtime_manager(manager),
    ):
        comp = component_api(name="pkg.slider", js="index-*.js")
    assert callable(comp)


def test_api_rejects_absolute_paths(tmp_path: Path) -> None:
    """API must reject absolute file paths for js/css inputs."""
    from streamlit.components.v2.component_manager import BidiComponentManager

    manager = BidiComponentManager()
    manager.clear()

    package_root = tmp_path / "pkg"
    asset_dir = package_root / "assets"
    asset_dir.mkdir(parents=True)
    js_file = asset_dir / "index.js"
    js_file.write_text("export default function(){}")

    manifest = ComponentManifest(
        name="pkg",
        version="0.0.1",
        components=[ComponentConfig(name="slider", asset_dir="assets")],
    )
    manager.register_from_manifest(manifest, package_root)

    abs_js = str(js_file.resolve())
    abs_css = str((asset_dir / "index.css").resolve())
    (asset_dir / "index.css").write_text(".x{}")

    with (
        patch.object(Runtime, "exists", return_value=True),
        _with_runtime_manager(manager),
    ):
        with pytest.raises(StreamlitComponentRegistryError):
            component_api(name="pkg.slider", js=abs_js)
        with pytest.raises(StreamlitComponentRegistryError):
            component_api(name="pkg.slider", css=abs_css)


def test_api_errors_when_missing_manifest_registration(tmp_path: Path) -> None:
    """If component is not declared in pyproject.toml, file-backed API must error."""
    from streamlit.components.v2.component_manager import BidiComponentManager

    manager = BidiComponentManager()
    manager.clear()

    # No manifest registration for manager
    package_root = tmp_path / "pkg"
    asset_dir = package_root / "assets"
    asset_dir.mkdir(parents=True)
    js_file = asset_dir / "index.js"
    js_file.write_text("export default function(){}")

    with (
        patch.object(Runtime, "exists", return_value=True),
        _with_runtime_manager(manager),
    ):
        with pytest.raises(StreamlitAPIException):
            component_api(name="pkg.slider", js=str(js_file))


def test_api_rejects_non_string_types(tmp_path: Path) -> None:
    """Reject non-string, non-None values for js/css parameters."""
    from streamlit.components.v2.component_manager import BidiComponentManager

    manager = BidiComponentManager()
    manager.clear()

    package_root = tmp_path / "pkg"
    asset_dir = package_root / "assets"
    asset_dir.mkdir(parents=True)
    (asset_dir / "index.js").write_text("export default function(){}")

    manifest = ComponentManifest(
        name="pkg",
        version="0.0.1",
        components=[ComponentConfig(name="slider", asset_dir="assets")],
    )
    manager.register_from_manifest(manifest, package_root)

    with (
        patch.object(Runtime, "exists", return_value=True),
        _with_runtime_manager(manager),
    ):
        with pytest.raises(StreamlitInvalidParameterTypeError):
            component_api(name="pkg.slider", js=123)  # type: ignore[arg-type]
        with pytest.raises(StreamlitInvalidParameterTypeError):
            component_api(name="pkg.slider", css=["invalid"])  # type: ignore[arg-type]
