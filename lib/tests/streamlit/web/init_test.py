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

"""Unit tests for the ``streamlit init`` CLI command."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import click
import pytest
from click.testing import CliRunner

import streamlit as st
from streamlit.testing.v1 import AppTest
from streamlit.web import cli
from streamlit.web import init as st_init

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def isolated_utils_module() -> Iterator[None]:
    """Isolate ``utils`` imports and ``st.cache_data`` during scaffolded AppTest runs."""

    def _pop_utils() -> dict[str, Any]:
        return {
            name: sys.modules.pop(name)
            for name in list(sys.modules)
            if name == "utils" or name.startswith("utils.")
        }

    saved = _pop_utils()
    st.cache_data.clear()
    yield
    st.cache_data.clear()
    _pop_utils()
    sys.modules.update(saved)


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [
        ("my-sales-app", "my-sales-app"),
        ("My Sales App", "my-sales-app"),
        ("sales_tracker_2026", "sales-tracker-2026"),
        ("  --Hello!! World--  ", "hello-world"),
        ("streamlit", "streamlit-app"),
        ("Streamlit", "streamlit-app"),
        ("!!!", "my-app"),
        ("", "my-app"),
    ],
    ids=[
        "kebab_case",
        "spaced_title",
        "snake_case",
        "punctuation_and_padding",
        "streamlit_self_dep_avoided",
        "streamlit_uppercase_self_dep_avoided",
        "symbols_only_fallback",
        "empty_fallback",
    ],
)
def test_normalize_package_name(raw_name: str, expected: str) -> None:
    """Project names normalize to valid PEP 508 lowercase kebab-case slugs."""
    assert st_init._normalize_package_name(raw_name) == expected


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [
        ("my-sales-app", "My sales app"),
        ("sales_tracker", "Sales tracker"),
        ("my app", "My app"),
        ("Sales Dashboard", "Sales Dashboard"),
        ("MyApp", "MyApp"),
        ("dashboard", "Dashboard"),
        ("   ", "My app"),
        ("---", "My app"),
    ],
    ids=[
        "kebab_case",
        "snake_case",
        "lowercase_spaced_sentence_cased",
        "spaced_title_preserved",
        "camel_case_preserved",
        "single_lowercase_word",
        "whitespace_fallback",
        "separators_only_fallback",
    ],
)
def test_format_app_title(raw_name: str, expected: str) -> None:
    """App titles format slugs nicely while preserving explicit user titles."""
    assert st_init._format_app_title(raw_name) == expected


def test_init_simple_template_creates_valid_runnable_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simple template creates valid pyproject.toml, .gitignore, and runnable app."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    result = runner.invoke(
        cli.main, ["init", "sales-tracker", "--template", "simple", "--yes"]
    )

    assert result.exit_code == 0
    project_dir = tmp_path / "sales-tracker"
    pyproject = tomllib.loads(
        (project_dir / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["name"] == "sales-tracker"
    assert pyproject["project"]["dependencies"] == ["streamlit"]
    assert pyproject["tool"]["uv"]["package"] is False
    assert (project_dir / ".gitignore").is_file()
    assert not (project_dir / "AGENTS.md").exists()
    assert not (project_dir / "app_pages").exists()

    at = AppTest.from_file(project_dir / "streamlit_app.py", default_timeout=30).run()
    assert not at.exception
    assert at.title[0].value == "Sales tracker"


def test_init_simple_template_with_emoji_title_runs_in_apptest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Non-BMP emoji titles generate valid UTF-8 Python literals that run cleanly."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    result = runner.invoke(
        cli.main, ["init", "🚀 Rocket App", "--template", "simple", "--yes"]
    )

    assert result.exit_code == 0
    project_dir = tmp_path / "🚀 Rocket App"
    app_source = (project_dir / "streamlit_app.py").read_text(encoding="utf-8")
    assert "\\ud83d" not in app_source
    assert "🚀 Rocket App" in app_source

    at = AppTest.from_file(project_dir / "streamlit_app.py", default_timeout=30).run()
    assert not at.exception
    assert at.title[0].value == "🚀 Rocket App"


def test_init_streamlit_directory_avoids_self_dependency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory named 'streamlit' keeps its folder/title but avoids self-dependency."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    result = runner.invoke(cli.main, ["init", "streamlit", "--yes"])

    assert result.exit_code == 0
    project_dir = tmp_path / "streamlit"
    assert project_dir.is_dir()
    pyproject = tomllib.loads(
        (project_dir / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["name"] == "streamlit-app"
    assert '"Streamlit"' in (project_dir / "streamlit_app.py").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("raw_dir", ["", "   "], ids=["empty", "whitespace"])
def test_init_rejects_empty_or_whitespace_directory_arg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw_dir: str
) -> None:
    """Explicitly empty or whitespace-only DIRECTORY fails and points callers to '.'."""
    project_dir = tmp_path / "blank-arg-app"
    project_dir.mkdir()
    monkeypatch.chdir(project_dir)

    runner = CliRunner()
    result = runner.invoke(cli.main, ["init", raw_dir, "--yes"])

    assert result.exit_code != 0
    assert "DIRECTORY cannot be empty" in result.output
    assert "'.'" in result.output
    assert not (project_dir / "streamlit_app.py").exists()


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows strips trailing spaces from directory names",
)
def test_init_preserves_nonblank_directory_with_trailing_space(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Explicit non-blank directory paths preserve leading/trailing spaces verbatim."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    result = runner.invoke(cli.main, ["init", "my app ", "--yes"])

    assert result.exit_code == 0
    assert (tmp_path / "my app " / "streamlit_app.py").is_file()
    assert not (tmp_path / "my app").exists()


def test_init_yes_skips_prompts_and_launch_even_in_tty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Passing --yes skips prompts and app launch even when stdin is a TTY."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    with (
        patch("streamlit.web.init._is_interactive", return_value=True),
        patch("click.prompt") as mock_prompt,
        patch("click.confirm") as mock_confirm,
        patch("streamlit.web.cli._main_run") as mock_main_run,
    ):
        result = runner.invoke(cli.main, ["init", "--yes"])

    assert result.exit_code == 0
    mock_prompt.assert_not_called()
    mock_confirm.assert_not_called()
    mock_main_run.assert_not_called()
    assert (tmp_path / "streamlit_app.py").is_file()


def test_init_non_tty_without_yes_uses_defaults_and_skips_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Non-TTY invocation without --yes uses defaults without prompting or launching."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    with (
        patch("streamlit.web.init._is_interactive", return_value=False),
        patch("click.prompt") as mock_prompt,
        patch("click.confirm") as mock_confirm,
        patch("streamlit.web.cli._main_run") as mock_main_run,
    ):
        result = runner.invoke(cli.main, ["init"])

    assert result.exit_code == 0
    mock_prompt.assert_not_called()
    mock_confirm.assert_not_called()
    mock_main_run.assert_not_called()
    assert (tmp_path / "streamlit_app.py").is_file()


@pytest.mark.usefixtures("isolated_utils_module")
def test_init_advanced_template_scaffolds_project_starter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Advanced template copies project-starter, renames AGENTS.template.md to AGENTS.md, and sets names."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    result = runner.invoke(
        cli.main, ["init", "revenue-hub", "--template", "advanced", "--yes"]
    )

    assert result.exit_code == 0
    project_dir = tmp_path / "revenue-hub"

    expected_files = (
        "pyproject.toml",
        ".gitignore",
        "AGENTS.md",
        "README.md",
        ".streamlit/config.toml",
        "streamlit_app.py",
        "app_pages/home.py",
        "app_pages/about.py",
        "utils/__init__.py",
        "utils/data.py",
        "tests/test_data.py",
        "tests/test_app.py",
    )
    for rel_path in expected_files:
        assert (project_dir / rel_path).is_file(), f"Missing {rel_path}"

    assert not (project_dir / "AGENTS.template.md").exists()

    pyproject = tomllib.loads(
        (project_dir / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["name"] == "revenue-hub"
    assert pyproject["project"]["dependencies"] == ["streamlit[performance]"]

    readme = (project_dir / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# Revenue hub\n")

    at = AppTest.from_file(project_dir / "streamlit_app.py", default_timeout=30).run()
    assert not at.exception
    assert at.title[0].value == "Home"


def test_init_dot_directory_resolves_basename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Explicit '.' resolves the current folder's basename as the project name."""
    project_dir = tmp_path / "dot-target-app"
    project_dir.mkdir()
    monkeypatch.chdir(project_dir)

    runner = CliRunner()
    result = runner.invoke(cli.main, ["init", ".", "--yes"])

    assert result.exit_code == 0
    pyproject = tomllib.loads(
        (project_dir / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["name"] == "dot-target-app"


def test_init_non_interactive_non_empty_cwd_creates_default_subdirectory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Running init --yes without directory in a non-empty cwd creates ./my-app/."""
    (tmp_path / "existing.txt").write_text("keep me", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    runner = CliRunner()
    result = runner.invoke(cli.main, ["init", "--yes"])

    assert result.exit_code == 0
    target_dir = tmp_path / "my-app"
    assert target_dir.is_dir()
    assert not (tmp_path / "streamlit_app.py").exists()
    pyproject = tomllib.loads(
        (target_dir / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["name"] == "my-app"


def test_init_treats_workspace_metadata_dir_as_effectively_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ignored metadata/venv/editor entries still allow in-place scaffolding."""
    project_dir = tmp_path / "fresh-workspace"
    project_dir.mkdir()
    for dirname in (".git", ".venv", "venv", ".vscode", ".idea"):
        (project_dir / dirname).mkdir()
    for filename in (".DS_Store", "Thumbs.db", ".python-version"):
        (project_dir / filename).write_text("", encoding="utf-8")
    monkeypatch.chdir(project_dir)

    runner = CliRunner()
    result = runner.invoke(cli.main, ["init", "--yes"])

    assert result.exit_code == 0
    assert (project_dir / "streamlit_app.py").is_file()
    assert not (project_dir / "my-app").exists()
    pyproject = tomllib.loads(
        (project_dir / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["name"] == "fresh-workspace"


def test_init_interactive_empty_cwd_initializes_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Interactive init in an empty cwd prompts for name/template and writes in place."""
    project_dir = tmp_path / "my-empty-repo"
    project_dir.mkdir()
    (project_dir / ".git").mkdir()
    monkeypatch.chdir(project_dir)

    runner = CliRunner()
    # Accept default name, enter invalid template then 's', decline running the app.
    with patch("streamlit.web.init._is_interactive", return_value=True):
        result = runner.invoke(cli.main, ["init"], input="\nx\ns\nn\n")

    assert result.exit_code == 0
    assert "Invalid choice." in result.output
    pyproject = tomllib.loads(
        (project_dir / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["name"] == "my-empty-repo"
    assert (project_dir / "streamlit_app.py").is_file()


def test_init_interactive_non_empty_cwd_creates_subdirectory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Interactive init in a non-empty cwd creates a named subdirectory."""
    (tmp_path / "existing.txt").write_text("keep me", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    runner = CliRunner()
    # Enter custom title, choose 'a' (advanced), decline running the app.
    with patch("streamlit.web.init._is_interactive", return_value=True):
        result = runner.invoke(cli.main, ["init"], input="Sales Portal\na\nn\n")

    assert result.exit_code == 0
    target_dir = tmp_path / "sales-portal"
    assert target_dir.is_dir()
    assert not (tmp_path / "streamlit_app.py").exists()
    assert (target_dir / "AGENTS.md").is_file()
    pyproject = tomllib.loads(
        (target_dir / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["name"] == "sales-portal"
    assert (
        (target_dir / "README.md")
        .read_text(encoding="utf-8")
        .startswith("# Sales Portal\n")
    )


def test_init_refuses_to_overwrite_existing_files_without_force(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Existing files abort init unless --force is passed."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "streamlit_app.py").write_text("# custom app\n", encoding="utf-8")

    runner = CliRunner()
    blocked = runner.invoke(cli.main, ["init", ".", "--yes"])

    assert blocked.exit_code != 0
    assert "Refusing to overwrite existing files" in blocked.output
    assert "streamlit_app.py" in blocked.output
    assert (tmp_path / "streamlit_app.py").read_text(encoding="utf-8") == (
        "# custom app\n"
    )
    assert not (tmp_path / "pyproject.toml").exists()

    forced = runner.invoke(cli.main, ["init", ".", "--yes", "--force"])
    assert forced.exit_code == 0
    assert "import streamlit as st" in (tmp_path / "streamlit_app.py").read_text(
        encoding="utf-8"
    )


def test_init_blocks_dangling_symlink_and_unlinks_with_force(
    tmp_path: Path,
) -> None:
    """Dangling symlinks count as conflicts and --force unlinks instead of writing through."""
    project_dir = tmp_path / "sym-app"
    project_dir.mkdir()
    outside_target = tmp_path / "outside.py"
    symlink_path = project_dir / "streamlit_app.py"
    try:
        symlink_path.symlink_to(outside_target)
    except OSError:  # pragma: no cover - Windows without symlink privilege
        pytest.skip("Symlinks not supported in this environment")

    runner = CliRunner()
    blocked = runner.invoke(cli.main, ["init", str(project_dir), "--yes"])
    assert blocked.exit_code != 0
    assert "streamlit_app.py" in blocked.output
    assert not outside_target.exists()

    forced = runner.invoke(cli.main, ["init", str(project_dir), "--yes", "--force"])
    assert forced.exit_code == 0
    assert not symlink_path.is_symlink()
    assert symlink_path.is_file()
    assert not outside_target.exists()


def test_init_rejects_linked_parent_directory_escaping_project(
    tmp_path: Path,
) -> None:
    """Reject linked parent directories resolving outside project_dir, including non-symlink junctions."""
    project_dir = tmp_path / "sym-parent-app"
    project_dir.mkdir()
    outside_pages = tmp_path / "outside_pages"
    outside_pages.mkdir()
    outside_config = tmp_path / "outside_config"
    outside_config.mkdir()
    shared_config = outside_config / "config.toml"
    shared_config.write_text("# shared config\n", encoding="utf-8")

    try:
        (project_dir / "app_pages").symlink_to(outside_pages, target_is_directory=True)
        (project_dir / ".streamlit").symlink_to(
            outside_config, target_is_directory=True
        )
    except OSError:  # pragma: no cover - Windows without symlink privilege
        pytest.skip("Symlinks not supported in this environment")

    runner = CliRunner()
    blocked = runner.invoke(
        cli.main, ["init", str(project_dir), "--template", "advanced", "--yes"]
    )
    assert blocked.exit_code != 0
    assert "linked directory outside" in blocked.output
    assert list(outside_pages.iterdir()) == []
    assert not (project_dir / "pyproject.toml").exists()

    # Simulate Windows NTFS directory junctions where Path.is_symlink() is False.
    with patch.object(Path, "is_symlink", return_value=False):
        forced = runner.invoke(
            cli.main,
            ["init", str(project_dir), "--template", "advanced", "--yes", "--force"],
        )
    assert forced.exit_code != 0
    assert "linked directory outside" in forced.output
    assert shared_config.read_text(encoding="utf-8") == "# shared config\n"
    assert list(outside_pages.iterdir()) == []
    assert not (project_dir / "pyproject.toml").exists()


@pytest.mark.parametrize("kind", ["dir", "file", "symlink"])
def test_init_rejects_existing_auto_selected_child_path_even_with_force(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """Reject an existing ./my-app directory, file, or symlink when DIRECTORY is omitted."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "existing.txt").write_text("keep\n", encoding="utf-8")
    child = workspace / "my-app"

    outside_app: Path | None = None
    if kind == "dir":
        child.mkdir()
        (child / "keep.txt").write_text("keep dir\n", encoding="utf-8")
    elif kind == "file":
        child.write_text("keep file\n", encoding="utf-8")
    else:
        outside = tmp_path / "outside"
        outside.mkdir()
        outside_app = outside / "streamlit_app.py"
        outside_app.write_text("# keep outside\n", encoding="utf-8")
        try:
            child.symlink_to(outside, target_is_directory=True)
        except OSError:  # pragma: no cover - Windows without symlink privilege
            pytest.skip("Symlinks not supported in this environment")

    monkeypatch.chdir(workspace)
    runner = CliRunner()

    for args in (["init", "--yes"], ["init", "--yes", "--force"]):
        result = runner.invoke(cli.main, args)
        assert result.exit_code != 0
        assert "already exists" in result.output
        assert "DIRECTORY" in result.output

    if kind == "dir":
        assert not (child / "streamlit_app.py").exists()
        assert (child / "keep.txt").read_text(encoding="utf-8") == "keep dir\n"
    elif kind == "file":
        assert child.read_text(encoding="utf-8") == "keep file\n"
    else:
        assert outside_app is not None
        assert outside_app.read_text(encoding="utf-8") == "# keep outside\n"


def test_init_rejects_file_blocking_required_parent_directory(
    tmp_path: Path,
) -> None:
    """Abort before writing any files when a regular file occupies a required subdirectory."""
    project_dir = tmp_path / "blocked-parent-app"
    project_dir.mkdir()
    (project_dir / "app_pages").write_text("not a directory\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli.main,
        ["init", str(project_dir), "--template", "advanced", "--yes", "--force"],
    )

    assert result.exit_code != 0
    assert "Cannot create directory app_pages" in result.output
    assert not (project_dir / "pyproject.toml").exists()
    assert not (project_dir / "streamlit_app.py").exists()


def test_init_rejects_directory_at_planned_file_path_even_with_force(
    tmp_path: Path,
) -> None:
    """Abort before overwriting anything when a directory occupies a planned file path."""
    project_dir = tmp_path / "dir-at-file-app"
    project_dir.mkdir()
    (project_dir / "streamlit_app.py").mkdir()
    (project_dir / "pyproject.toml").write_text("# keep existing\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli.main,
        ["init", str(project_dir), "--template", "simple", "--yes", "--force"],
    )

    assert result.exit_code != 0
    assert "Cannot write file streamlit_app.py" in result.output
    assert (project_dir / "pyproject.toml").read_text(encoding="utf-8") == (
        "# keep existing\n"
    )


def test_init_advanced_skips_local_dev_and_secret_artifacts(tmp_path: Path) -> None:
    """Advanced template excludes editable-install caches, lockfiles, secrets, and symlinks."""
    fake_starter = tmp_path / "starter"
    (fake_starter / ".streamlit").mkdir(parents=True)
    (fake_starter / "__PYCACHE__").mkdir()
    (fake_starter / "pyproject.toml").write_text(
        'name = "streamlit-project-starter"\n', encoding="utf-8"
    )
    (fake_starter / "README.md").write_text(
        "# Streamlit project starter\n", encoding="utf-8"
    )
    (fake_starter / ".streamlit/config.toml").write_text("[theme]\n", encoding="utf-8")
    (fake_starter / ".streamlit/Secrets.toml").write_text("k='v'\n", encoding="utf-8")
    (fake_starter / ".ENV").write_text("SECRET=1\n", encoding="utf-8")
    (fake_starter / ".Env.Local").write_text("SECRET=2\n", encoding="utf-8")
    (fake_starter / ".env.example").write_text("PUBLIC=1\n", encoding="utf-8")
    (fake_starter / ".DS_Store").write_bytes(b"\x00")
    (fake_starter / "UV.LOCK").write_text("version = 1\n", encoding="utf-8")
    (fake_starter / "__PYCACHE__/mod.PYC").write_bytes(b"\x00\xff")
    (fake_starter / "stray.PYO").write_bytes(b"\x00\xff")
    (fake_starter / ".coverage").write_bytes(b"\x00\xff")

    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("do not copy\n", encoding="utf-8")
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "nested.txt").write_text("do not copy\n", encoding="utf-8")
    try:
        (fake_starter / "linked.txt").symlink_to(outside_file)
        (fake_starter / "linked_dir").symlink_to(outside_dir, target_is_directory=True)
    except OSError:  # pragma: no cover - Windows without symlink privilege
        pass

    with patch(
        "streamlit.web.init._get_project_starter_dir", return_value=fake_starter
    ):
        files = st_init._build_advanced_files("clean-app", "Clean app")

    assert sorted(p.as_posix() for p in files) == [
        ".env.example",
        ".streamlit/config.toml",
        "README.md",
        "pyproject.toml",
    ]
    assert not st_init._should_skip_template_path(Path(".Env.Example"))


def test_init_abort_exits_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelling an interactive prompt exits with code 1 and prints Aborted."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    with (
        patch("streamlit.web.init._is_interactive", return_value=True),
        patch("click.prompt", side_effect=click.Abort),
    ):
        result = runner.invoke(cli.main, ["init"])

    assert result.exit_code == 1
    assert "Aborted." in result.output


@pytest.mark.parametrize(
    ("uv_path", "template", "directory", "expected_snippets", "unexpected_snippets"),
    [
        (
            "/usr/local/bin/uv",
            "advanced",
            "uv-app",
            (
                "cd uv-app",
                "uv sync",
                "uv run streamlit run streamlit_app.py",
                "run inside uv-app for AI coding agents",
                "uv run streamlit skills",
            ),
            ("streamlit skills --yes",),
        ),
        (
            None,
            "advanced",
            ".",
            (
                "streamlit run streamlit_app.py",
                "Optional (for AI coding agents):",
                "streamlit skills",
            ),
            ("cd ", "uv sync", "run inside", "streamlit skills --yes"),
        ),
        (
            None,
            "advanced",
            "pip-app",
            (
                "cd pip-app",
                "streamlit run streamlit_app.py",
                "run inside pip-app for AI coding agents",
                "streamlit skills",
            ),
            ("uv sync", "streamlit skills --yes"),
        ),
        (
            "/usr/local/bin/uv",
            "simple",
            "uv-simple",
            (
                "cd uv-simple",
                "uv run streamlit run streamlit_app.py",
            ),
            ("uv sync", "streamlit skills"),
        ),
        (
            None,
            "simple",
            "my app/",
            (
                "cd 'my app/'",
                "streamlit run streamlit_app.py",
            ),
            ("uv sync", "//", "streamlit skills"),
        ),
        (
            None,
            "simple",
            ".",
            ("streamlit run streamlit_app.py",),
            ("cd ",),
        ),
    ],
    ids=[
        "advanced_with_uv",
        "advanced_without_uv_dot",
        "advanced_without_uv",
        "simple_with_uv",
        "simple_without_uv_spaces_and_slash",
        "simple_without_uv_dot",
    ],
)
def test_init_next_steps_adapt_to_uv_availability(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    uv_path: str | None,
    template: str,
    directory: str,
    expected_snippets: tuple[str, ...],
    unexpected_snippets: tuple[str, ...],
) -> None:
    """Printed next steps adapt to uv availability, template, and directory path."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "platform", "linux")
    runner = CliRunner()

    with patch("shutil.which", return_value=uv_path):
        result = runner.invoke(
            cli.main, ["init", directory, "--template", template, "--yes"]
        )

    assert result.exit_code == 0
    for snippet in expected_snippets:
        assert snippet in result.output
    for snippet in unexpected_snippets:
        assert snippet not in result.output


@pytest.mark.parametrize(
    ("display_dir", "expected_cd"),
    [
        ("my-app", "cd my-app"),
        (r"apps\my-app", r"cd apps\my-app"),
        ("my app", 'cd "my app"'),
        (r"apps\my app", r'cd "apps\my app"'),
    ],
    ids=["plain", "backslash_path", "spaces", "backslash_and_spaces"],
)
def test_init_next_steps_windows_quoting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    display_dir: str,
    expected_cd: str,
) -> None:
    """Windows next steps avoid POSIX single quotes and double-quote paths with spaces."""
    monkeypatch.setattr(sys, "platform", "win32")

    st_init._print_next_steps(display_dir, "simple", has_uv=False)
    output = capsys.readouterr().out

    assert expected_cd in output
    assert "'" not in output
    assert "streamlit run streamlit_app.py" in output


def test_init_raises_on_unknown_template(tmp_path: Path) -> None:
    """Passing an unrecognized template name raises a ClickException."""
    with pytest.raises(click.ClickException, match="Unknown template"):
        st_init.init_project(
            directory=str(tmp_path / "a"), template="unknown", yes=True
        )


def test_init_raises_on_missing_starter_dir(tmp_path: Path) -> None:
    """A missing bundled project-starter directory raises a ClickException."""
    missing_dir = tmp_path / "does-not-exist"
    with (
        patch("streamlit.web.init._get_project_starter_dir", return_value=missing_dir),
        pytest.raises(click.ClickException, match="not found"),
    ):
        st_init.init_project(
            directory=str(tmp_path / "b"), template="advanced", yes=True
        )


def test_init_write_oserror_raises_click_exception(tmp_path: Path) -> None:
    """Filesystem errors while writing files surface as a ClickException."""
    with (
        patch.object(Path, "open", side_effect=OSError("read-only filesystem")),
        pytest.raises(click.ClickException, match="Failed to write project files"),
    ):
        st_init.init_project(
            directory=str(tmp_path / "ro-app"), template="simple", yes=True
        )


def test_is_dir_effectively_empty_handles_nonexistent_and_oserror(
    tmp_path: Path,
) -> None:
    """Nonexistent dirs count as empty; unreadable dirs count as non-empty."""
    assert st_init._is_dir_effectively_empty(tmp_path / "missing") is True

    with patch.object(Path, "iterdir", side_effect=OSError("permission denied")):
        assert st_init._is_dir_effectively_empty(tmp_path) is False
