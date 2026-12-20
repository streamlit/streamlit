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

"""Unit tests for the `streamlit skills` CLI command."""

from __future__ import annotations

import errno
import io
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, get_args
from unittest.mock import patch

import click
import pytest
from click.testing import CliRunner

from streamlit.errors import NoSessionContext
from streamlit.web import cli, skills

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator


def _skip_if_symlinks_not_supported(tmp_path: Path) -> None:
    """Skip test if symlinks are not supported on this system."""
    test_link = tmp_path / ".symlink_test"
    test_target = tmp_path / ".symlink_target"
    test_target.mkdir(parents=True, exist_ok=True)
    try:
        test_link.symlink_to(test_target)
        test_link.unlink()
    except (OSError, NotImplementedError):
        pytest.skip(
            "Symlinks not supported on this system (requires privileges on Windows)"
        )


# POSIX-only: Windows ignores these bits, and root is exempt from them, so a
# test that relies on a directory being unreadable proves nothing there.
_needs_permission_bits = pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="permission bits do not gate reads on Windows or as root",
)


@contextmanager
def _unreadable(*dirs: Path) -> Generator[None, None, None]:
    """Set ``dirs`` to mode 0o000 so ``lstat()`` fails, then restore 0o700.

    Restores even on test failure: pytest cannot clean up a 0o000 ``tmp_path``.
    """
    for target in dirs:
        target.chmod(0o000)
    try:
        yield
    finally:
        for target in dirs:
            target.chmod(0o700)


def _copytree_failing_at(errors: dict[str, OSError]) -> Callable[..., None]:
    """A ``shutil.copytree`` side effect keyed on the destination path.

    ``errors`` maps a path fragment (``".claude/skills"``) to the error that
    destination raises; anything unnamed copies. Keyed on the destination rather
    than on call order, so a test still asserts what it means to if
    ``_get_global_target_dirs`` ever reorders its targets.
    """

    def side_effect(source: Path, destination: Path, *args: Any, **kwargs: Any) -> None:
        target = str(destination).replace("\\", "/")
        for fragment, error in errors.items():
            if fragment in target:
                raise error

    return side_effect


@pytest.fixture
def claude_code_present() -> bool | None:
    """Pinned return value for ``_is_claude_code_present``.

    Default ``False`` so tests are hermetic. Override to ``True`` to simulate
    Claude Code, or ``None`` to exercise the real detector.
    """
    return False


@pytest.fixture(autouse=True)
def _isolate_claude_detection(claude_code_present: bool | None) -> Iterator[None]:
    """Pin Claude Code detection and clear its process-lifetime cache per test.

    The real detector reads ``PATH``, so a local ``claude`` CLI would add a
    ``.claude/skills`` target in local runs but not in CI - a latent flake. The
    cache is cleared so tests do not inherit stale answers.
    """
    skills._is_claude_code_present.cache_clear()
    try:
        if claude_code_present is None:
            yield
        else:
            with patch.object(
                skills, "_is_claude_code_present", return_value=claude_code_present
            ):
                yield
    finally:
        skills._is_claude_code_present.cache_clear()


@pytest.fixture
def runner() -> CliRunner:
    """Create a CliRunner for testing CLI commands."""
    return CliRunner()


@pytest.fixture
def mock_source_skills_dir(tmp_path: Path) -> Path:
    """Create a mock bundled skills directory with a test skill."""
    source_dir = tmp_path / "streamlit" / ".agents" / "skills"
    skill_dir = source_dir / "developing-with-streamlit"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("# Test Skill\n", encoding="utf-8")
    return source_dir


@pytest.fixture
def mock_meta_skill_dir(tmp_path: Path) -> Path:
    """Create a mock bundled meta-skill directory.

    Mirrors the layout vendored in the wheel: a thin ``SKILL.md`` router plus a
    ``scripts/discover.py`` under ``.agents/meta-skill/developing-with-streamlit``.
    Returns the ``.agents/meta-skill`` dir (the source passed to the copy step),
    matching what :func:`skills._get_meta_skill_dir` returns.
    """
    meta_dir = tmp_path / "streamlit" / ".agents" / "meta-skill"
    skill_dir = meta_dir / "developing-with-streamlit"
    (skill_dir / "scripts").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("# Meta Skill\n", encoding="utf-8")
    (skill_dir / "scripts" / "discover.py").write_text(
        "print('discover')\n", encoding="utf-8"
    )
    return meta_dir


@contextmanager
def _cp1252_stdout() -> Generator[io.BytesIO, None, None]:
    """Replace stdout with one like a Windows pipe's, yielding its bytes.

    A pipe on Windows encodes in the ANSI code page (cp1252 for Western locales)
    with strict errors, so it cannot encode the install output's ✓/⚠/→ glyphs.
    A context manager rather than a fixture: pytest's output capture reinstalls
    its own ``sys.stdout`` between a fixture's setup and the test body.
    """
    raw = io.BytesIO()
    stdout = io.TextIOWrapper(raw, encoding="cp1252", newline="\n", write_through=True)
    try:
        with patch.object(sys, "stdout", stdout):
            yield raw
    finally:
        # Detach so the wrapper's finalizer leaves ``raw`` open for the caller.
        stdout.detach()


class TestGetSourceSkillsDir:
    """Tests for _get_source_skills_dir."""

    def test_returns_path_relative_to_streamlit_package(self) -> None:
        """Returns a path under the streamlit package directory."""
        result = skills._get_source_skills_dir()
        assert result.name == "skills"
        assert result.parent.name == ".agents"


class TestDiscoverSkills:
    """Tests for _discover_skills."""

    def test_discovers_skill_with_skill_md(self, tmp_path: Path) -> None:
        """Discovers directories containing SKILL.md."""
        skill_dir = tmp_path / "my-skill"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text("# Skill\n", encoding="utf-8")

        result = skills._discover_skills(tmp_path)
        assert result == ["my-skill"]

    def test_excludes_directories_without_skill_md(self, tmp_path: Path) -> None:
        """Excludes directories that don't contain SKILL.md."""
        (tmp_path / "not-a-skill").mkdir()
        result = skills._discover_skills(tmp_path)
        assert result == []

    def test_returns_sorted_skills(self, tmp_path: Path) -> None:
        """Returns skills sorted alphabetically."""
        for name in ["z-skill", "a-skill", "m-skill"]:
            skill_dir = tmp_path / name
            skill_dir.mkdir()
            (skill_dir / "SKILL.md").write_text("# Skill\n", encoding="utf-8")

        result = skills._discover_skills(tmp_path)
        assert result == ["a-skill", "m-skill", "z-skill"]

    def test_returns_empty_for_nonexistent_directory(self, tmp_path: Path) -> None:
        """Returns empty list if directory doesn't exist."""
        result = skills._discover_skills(tmp_path / "nonexistent")
        assert result == []


class TestGenerateGitignoreSnippet:
    """Tests for _generate_gitignore_snippet."""

    def test_generates_snippet_for_single_skill_single_target(
        self, tmp_path: Path
    ) -> None:
        """Generates correct snippet for one skill and one target directory."""
        project_root = tmp_path / "project"
        target_dirs = [project_root / ".agents" / "skills"]
        skill_names = ["developing-with-streamlit"]

        result = skills._generate_gitignore_snippet(
            skill_names, target_dirs, project_root
        )

        assert result == (
            "# Streamlit agent skills (environment-specific symlinks)\n"
            ".agents/skills/developing-with-streamlit"
        )

    def test_generates_snippet_for_multiple_targets(self, tmp_path: Path) -> None:
        """Generates entries for both .agents and .claude target directories."""
        project_root = tmp_path / "project"
        target_dirs = [
            project_root / ".agents" / "skills",
            project_root / ".claude" / "skills",
        ]
        skill_names = ["developing-with-streamlit"]

        result = skills._generate_gitignore_snippet(
            skill_names, target_dirs, project_root
        )

        assert ".agents/skills/developing-with-streamlit" in result
        assert ".claude/skills/developing-with-streamlit" in result
        assert "developing-with-streamlit/" not in result

    def test_generates_snippet_for_multiple_skills(self, tmp_path: Path) -> None:
        """Generates entries for all discovered skills."""
        project_root = tmp_path / "project"
        target_dirs = [project_root / ".agents" / "skills"]
        skill_names = ["developing-with-streamlit", "debugging-apps"]

        result = skills._generate_gitignore_snippet(
            skill_names, target_dirs, project_root
        )

        assert ".agents/skills/developing-with-streamlit" in result
        assert ".agents/skills/debugging-apps" in result
        assert "developing-with-streamlit/" not in result
        assert "debugging-apps/" not in result


class TestFindProjectRoot:
    """Tests for _find_project_root."""

    @pytest.mark.parametrize(
        "marker_dir",
        [".agents", ".claude"],
        ids=["agents", "claude"],
    )
    def test_uses_cwd_when_marker_dir_exists(
        self, tmp_path: Path, marker_dir: str
    ) -> None:
        """Uses cwd when .agents or .claude directory exists."""
        (tmp_path / marker_dir).mkdir()
        with (
            patch("pathlib.Path.cwd", return_value=tmp_path),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = skills._find_project_root()
        assert result == tmp_path

    def test_finds_git_root(self, tmp_path: Path) -> None:
        """Walks up to find the nearest .git directory."""
        (tmp_path / ".git").mkdir()
        subdir = tmp_path / "sub" / "dir"
        subdir.mkdir(parents=True)

        with (
            patch("pathlib.Path.cwd", return_value=subdir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = skills._find_project_root()
        assert result == tmp_path

    def test_uses_cwd_when_no_git_found(self, tmp_path: Path) -> None:
        """Falls back to cwd when no .git is found."""
        subdir = tmp_path / "sub" / "dir"
        subdir.mkdir(parents=True)

        with (
            patch("pathlib.Path.cwd", return_value=subdir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = skills._find_project_root()
        assert result == subdir

    def test_prefers_local_agents_over_git_root(self, tmp_path: Path) -> None:
        """Prefers cwd with .agents over parent git root."""
        (tmp_path / ".git").mkdir()
        subdir = tmp_path / "sub"
        subdir.mkdir()
        (subdir / ".agents").mkdir()

        with (
            patch("pathlib.Path.cwd", return_value=subdir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = skills._find_project_root()
        assert result == subdir

    def test_finds_parent_agents_before_git_root(self, tmp_path: Path) -> None:
        """Walks up to find an existing project agent directory."""
        project_dir = tmp_path / "project"
        (project_dir / ".agents").mkdir(parents=True)
        subdir = project_dir / "sub" / "dir"
        subdir.mkdir(parents=True)

        with (
            patch("pathlib.Path.cwd", return_value=subdir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = skills._find_project_root()

        assert result == project_dir

    def test_does_not_use_home_claude_dir_as_project_root(self, tmp_path: Path) -> None:
        """Does not treat ~/.claude as a project-local agent directory."""
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)
        subdir = home / "workspace" / "project"
        subdir.mkdir(parents=True)

        with (
            patch("pathlib.Path.cwd", return_value=subdir),
            patch("pathlib.Path.home", return_value=home),
        ):
            result = skills._find_project_root()

        assert result == subdir

    def test_does_not_use_home_git_dir_as_project_root(self, tmp_path: Path) -> None:
        """Does not treat ~/.git as the project root (rare but possible)."""
        home = tmp_path / "home"
        (home / ".git").mkdir(parents=True)
        subdir = home / "workspace" / "project"
        subdir.mkdir(parents=True)

        with (
            patch("pathlib.Path.cwd", return_value=subdir),
            patch("pathlib.Path.home", return_value=home),
        ):
            result = skills._find_project_root()

        # Should fall back to cwd since ~/.git should be excluded
        assert result == subdir

    @pytest.mark.parametrize(
        "marker_name",
        [".agents", ".claude"],
        ids=["agents-file", "claude-file"],
    )
    def test_ignores_marker_files_only_matches_directories(
        self, tmp_path: Path, marker_name: str
    ) -> None:
        """Ignores .agents or .claude files (only directories count as markers)."""
        # Create a file named .agents or .claude (not a directory)
        (tmp_path / marker_name).write_text("not a directory", encoding="utf-8")
        subdir = tmp_path / "sub" / "dir"
        subdir.mkdir(parents=True)

        with (
            patch("pathlib.Path.cwd", return_value=subdir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = skills._find_project_root()

        # Should fall back to cwd since file markers don't count
        assert result == subdir

    @pytest.mark.parametrize(
        "marker_dir",
        [".agents", ".claude"],
        ids=["agents", "claude"],
    )
    def test_does_not_use_home_marker_when_cwd_is_home(
        self, tmp_path: Path, marker_dir: str
    ) -> None:
        """Does not treat ~/.agents or ~/.claude as project marker when cwd==home.

        When running `streamlit skills` from the home directory with ~/.claude
        or ~/.agents existing, the function should not treat home as a project
        root. Instead, it should fall back to returning cwd (home) via the
        default fallback, not via marker detection.
        """
        home = tmp_path / "home"
        (home / marker_dir).mkdir(parents=True)
        # Also add a .git directory to verify marker detection was skipped
        # (if markers were checked first and matched, .git wouldn't be reached)
        (home / ".git").mkdir()

        with (
            patch("pathlib.Path.cwd", return_value=home),
            patch("pathlib.Path.home", return_value=home),
        ):
            result = skills._find_project_root()

        # Should return home, but via the fallback path (since both marker and
        # git root detection skip home). The function correctly avoids treating
        # home directory as a project even when it has agent directories.
        assert result == home

    def test_falls_back_to_cwd_when_cwd_is_ancestor_of_app(
        self, tmp_path: Path
    ) -> None:
        """No marker, but cwd is an ancestor of the app dir: install into cwd.

        Mirrors ``cd repo && streamlit run sub/app.py`` with no project marker —
        the developer expects skills in ``repo``, not the nested app-script dir.
        """
        repo = tmp_path / "repo"
        app_dir = repo / "sub" / "app"
        app_dir.mkdir(parents=True)
        with (
            patch("pathlib.Path.cwd", return_value=repo),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = skills._find_project_root(app_dir)
        assert result == repo

    def test_falls_back_to_start_when_cwd_unrelated_to_app(
        self, tmp_path: Path
    ) -> None:
        """No marker and cwd is NOT an ancestor of the app dir: use the app dir.

        Mirrors ``cd /tmp && streamlit run /proj/app.py`` — the unrelated cwd
        must never become the install root.
        """
        unrelated = tmp_path / "elsewhere"
        unrelated.mkdir()
        app_dir = tmp_path / "proj" / "app"
        app_dir.mkdir(parents=True)
        with (
            patch("pathlib.Path.cwd", return_value=unrelated),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = skills._find_project_root(app_dir)
        assert result == app_dir

    def test_does_not_fall_back_to_home_even_when_cwd_is_home_ancestor(
        self, tmp_path: Path
    ) -> None:
        """No marker and cwd is home (an ancestor of the app dir): use the app
        dir, never install project-local skills into the home directory.
        """
        home = tmp_path / "home"
        app_dir = home / "proj" / "app"
        app_dir.mkdir(parents=True)
        with (
            patch("pathlib.Path.cwd", return_value=home),
            patch("pathlib.Path.home", return_value=home),
        ):
            result = skills._find_project_root(app_dir)
        assert result == app_dir

    def test_treats_unresolvable_paths_as_not_home(self, tmp_path: Path) -> None:
        """OSError while resolving a candidate path must not abort the search."""
        start = tmp_path / "proj"
        start.mkdir()
        (start / ".claude").mkdir()

        original_resolve = Path.resolve

        def fake_resolve(self: Path, *args: object, **kwargs: object) -> Path:
            if self == start:
                raise OSError("cannot resolve")
            return original_resolve(self, *args, **kwargs)

        with patch.object(Path, "resolve", fake_resolve):
            assert skills._find_project_root(start) == start


class TestGetProjectTargetDirs:
    """Tests for _get_project_target_dirs."""

    def test_always_includes_agents_skills(self, tmp_path: Path) -> None:
        """Always includes .agents/skills/ in targets."""
        with patch("pathlib.Path.home", return_value=tmp_path / "home"):
            result = skills._get_project_target_dirs(tmp_path)
        assert tmp_path / ".agents" / "skills" in result

    @pytest.mark.parametrize(
        ("claude_present", "expected_in_result"),
        [(True, True), (False, False)],
        ids=["claude-present", "claude-absent"],
    )
    def test_claude_skills_conditional_on_claude_code(
        self, tmp_path: Path, claude_present: bool, expected_in_result: bool
    ) -> None:
        """Includes .claude/skills/ only when Claude Code appears installed."""
        with patch.object(
            skills, "_is_claude_code_present", return_value=claude_present
        ):
            result = skills._get_project_target_dirs(tmp_path)

        assert (tmp_path / ".claude" / "skills" in result) == expected_in_result


class TestGetGlobalTargetDirs:
    """Tests for _get_global_target_dirs."""

    def test_always_includes_home_agents_skills(self, tmp_path: Path) -> None:
        """Always includes ~/.agents/skills/ in targets."""
        home = tmp_path / "home"
        home.mkdir(parents=True)

        with patch("pathlib.Path.home", return_value=home):
            result = skills._get_global_target_dirs()

        assert home / ".agents" / "skills" in result

    @pytest.mark.parametrize(
        ("claude_present", "expected_in_result"),
        [(True, True), (False, False)],
        ids=["claude-present", "claude-absent"],
    )
    def test_claude_skills_conditional_on_claude_code(
        self, tmp_path: Path, claude_present: bool, expected_in_result: bool
    ) -> None:
        """Includes ~/.claude/skills/ only when Claude Code appears installed."""
        home = tmp_path / "home"
        home.mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(
                skills, "_is_claude_code_present", return_value=claude_present
            ),
        ):
            result = skills._get_global_target_dirs()

        assert (home / ".claude" / "skills" in result) == expected_in_result


class TestIsClaudeCodePresent:
    """Tests for _is_claude_code_present."""

    @pytest.fixture
    def claude_code_present(self) -> bool | None:
        """Use the real detector: this class tests it directly."""
        return None

    @pytest.mark.parametrize(
        ("marker", "expected"),
        [(".claude", True), (".claude.json", True), (None, False)],
        ids=["claude-dir", "claude-json", "neither"],
    )
    def test_detects_home_markers(
        self, tmp_path: Path, marker: str | None, expected: bool
    ) -> None:
        """Either ~/.claude or ~/.claude.json counts as present; neither, with no
        CLI on PATH, does not."""
        home = tmp_path / "home"
        home.mkdir(parents=True)
        if marker == ".claude":
            (home / marker).mkdir()
        elif marker:
            (home / marker).write_text("{}")

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(skills.shutil, "which", return_value=None),
        ):
            assert skills._is_claude_code_present() is expected

    def test_detects_cli_on_path_without_home_dir(self, tmp_path: Path) -> None:
        """A CLI on PATH counts even when ~/.claude does not exist yet.

        Claude Code is present but has not created ~/.claude, so the installer
        must still write .claude/skills.
        """
        home = tmp_path / "home"
        home.mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(skills.shutil, "which", return_value="/usr/local/bin/claude"),
        ):
            assert skills._is_claude_code_present() is True

    def test_falls_back_to_path_when_home_cannot_be_resolved(self) -> None:
        """An unresolvable home still leaves the PATH signal usable.

        ``Path.home()`` raises when the home directory cannot be determined. The
        marker checks are impossible then, but a project-local .claude/skills
        install needs no home dir, so giving up here would skip it needlessly.
        """
        with (
            patch("pathlib.Path.home", side_effect=RuntimeError("no home")),
            patch.object(skills.shutil, "which", return_value="/usr/local/bin/claude"),
        ):
            assert skills._is_claude_code_present() is True

    def test_is_cached_across_calls(self, tmp_path: Path) -> None:
        """The result is cached: repeated calls do not re-walk PATH.

        The nudge display gate calls this on every rerun, so caching matters.
        """
        home = tmp_path / "home"
        home.mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(skills.shutil, "which", return_value=None) as mock_which,
        ):
            for _ in range(3):
                assert skills._is_claude_code_present() is False

        assert mock_which.call_count == 1


class TestClaudeCliOnPath:
    """Tests for _claude_cli_on_path."""

    def test_absent_cli_is_not_detected(self) -> None:
        """No ``claude`` anywhere on PATH means not present."""
        with patch.object(skills.shutil, "which", return_value=None):
            assert skills._claude_cli_on_path() is False

    def test_windows_ignores_a_hit_in_the_current_directory(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A claude.exe in the checkout must not decide where we write.

        On Windows ``shutil.which`` searches the current directory before PATH
        whatever PATH says, and returns the bare relative name for such a hit, so
        a repo shipping claude.exe/.bat/.cmd would otherwise get a .claude/skills/
        dir written into it.
        """
        (tmp_path / "claude.exe").write_text("", encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        with (
            patch.object(skills.env_util, "IS_WINDOWS", True),
            patch.object(skills.shutil, "which", return_value="claude.exe"),
            patch.dict(os.environ, {"PATH": str(tmp_path / "elsewhere")}),
        ):
            assert skills._claude_cli_on_path() is False

    def test_windows_accepts_a_hit_in_a_real_path_entry(self, tmp_path: Path) -> None:
        """A genuine PATH install is still detected on Windows."""
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()

        with (
            patch.object(skills.env_util, "IS_WINDOWS", True),
            patch.object(
                skills.shutil, "which", return_value=str(bin_dir / "claude.exe")
            ),
            patch.dict(os.environ, {"PATH": str(bin_dir)}),
        ):
            assert skills._claude_cli_on_path() is True

    def test_windows_accepts_cwd_when_dot_is_on_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A user who put "." on PATH gets the cwd hit the checkout does not.

        The cwd filter above targets a claude.exe the repo happens to ship, not a
        directory the user asked to be searched, so "." on PATH must still count.
        """
        (tmp_path / "claude.exe").write_text("", encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        with (
            patch.object(skills.env_util, "IS_WINDOWS", True),
            patch.object(skills.shutil, "which", return_value="claude.exe"),
            patch.dict(os.environ, {"PATH": "."}),
        ):
            assert skills._claude_cli_on_path() is True


class TestAreSkillsInstalled:
    """Tests for are_skills_installed."""

    def test_returns_false_when_not_installed(self, tmp_path: Path) -> None:
        """Returns False when no skill is found in any target directory."""
        project_dir = tmp_path / "project" / ".agents" / "skills"
        global_dir = tmp_path / "home" / ".agents" / "skills"

        with (
            patch.object(skills, "_find_project_root", return_value=tmp_path),
            patch.object(
                skills, "_get_project_target_dirs", return_value=[project_dir]
            ),
            patch.object(skills, "_get_global_target_dirs", return_value=[global_dir]),
        ):
            assert skills.are_skills_installed() is False

    def test_partial_install_in_scope_counts_as_not_installed(
        self, tmp_path: Path
    ) -> None:
        """A scope with .agents but not .claude is not a complete install.

        The user ran `streamlit skills` before Claude Code existed, so only
        .agents/skills was written. Once ~/.claude appears, Claude Code cannot see
        the skill - and returning True here would stop anything from ever
        prompting them again.
        """
        agents_dir = tmp_path / "home" / ".agents" / "skills"
        (agents_dir / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)
        claude_dir = tmp_path / "home" / ".claude" / "skills"

        with (
            patch.object(skills, "_find_project_root", side_effect=OSError),
            patch.object(
                skills, "_get_global_target_dirs", return_value=[agents_dir, claude_dir]
            ),
        ):
            assert skills.are_skills_installed() is False

    def test_complete_install_in_scope_counts_as_installed(
        self, tmp_path: Path
    ) -> None:
        """Every target dir for the scope having the skill is a complete install."""
        agents_dir = tmp_path / "home" / ".agents" / "skills"
        claude_dir = tmp_path / "home" / ".claude" / "skills"
        for target in (agents_dir, claude_dir):
            (target / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

        with (
            patch.object(skills, "_find_project_root", side_effect=OSError),
            patch.object(
                skills, "_get_global_target_dirs", return_value=[agents_dir, claude_dir]
            ),
        ):
            assert skills.are_skills_installed() is True

    def test_global_only_install_is_not_reported_as_partial(
        self, tmp_path: Path
    ) -> None:
        """A deliberate global-only install is not reported as missing.

        Completeness is judged per scope, so someone who installed globally is
        not prompted just because the current project has no local copy.
        """
        project_dir = tmp_path / "project" / ".agents" / "skills"
        global_dir = tmp_path / "home" / ".agents" / "skills"
        (global_dir / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

        with (
            patch.object(skills, "_find_project_root", return_value=tmp_path),
            patch.object(
                skills, "_get_project_target_dirs", return_value=[project_dir]
            ),
            patch.object(skills, "_get_global_target_dirs", return_value=[global_dir]),
        ):
            assert skills.are_skills_installed() is True

    def test_complete_global_is_not_masked_by_a_partial_project(
        self, tmp_path: Path
    ) -> None:
        """A complete scope wins even when the other scope is half-installed.

        Reachable in the wild: a project install predating Claude Code (or a
        teammate's committed .agents/skills entry) alongside a later complete
        global one. Claude Code loads the skill from ~/.claude/skills there, so
        the skill loads and the user must not be told to install every run.
        """
        project_agents = tmp_path / "project" / ".agents" / "skills"
        project_claude = tmp_path / "project" / ".claude" / "skills"
        (project_agents / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)
        global_dirs = [
            tmp_path / "home" / ".agents" / "skills",
            tmp_path / "home" / ".claude" / "skills",
        ]
        for target in global_dirs:
            (target / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

        with (
            patch.object(skills, "_find_project_root", return_value=tmp_path),
            patch.object(
                skills,
                "_get_project_target_dirs",
                return_value=[project_agents, project_claude],
            ),
            patch.object(skills, "_get_global_target_dirs", return_value=global_dirs),
        ):
            assert skills.are_skills_installed() is True

    def test_returns_true_when_installed_in_project(self, tmp_path: Path) -> None:
        """Returns True when the bundled skill exists in a project target dir."""
        project_dir = tmp_path / "project" / ".agents" / "skills"
        (project_dir / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)
        global_dir = tmp_path / "home" / ".agents" / "skills"

        with (
            patch.object(skills, "_find_project_root", return_value=tmp_path),
            patch.object(
                skills, "_get_project_target_dirs", return_value=[project_dir]
            ),
            patch.object(skills, "_get_global_target_dirs", return_value=[global_dir]),
        ):
            assert skills.are_skills_installed() is True

    def test_returns_true_when_installed_as_symlink(self, tmp_path: Path) -> None:
        """Returns True when the bundled skill is a symlink (project install)."""
        _skip_if_symlinks_not_supported(tmp_path)

        source = tmp_path / "source-skill"
        source.mkdir()
        global_dir = tmp_path / "home" / ".agents" / "skills"
        global_dir.mkdir(parents=True)
        (global_dir / skills._GLOBAL_SKILL_NAME).symlink_to(source)

        with (
            patch.object(skills, "_find_project_root", return_value=tmp_path),
            patch.object(skills, "_get_project_target_dirs", return_value=[]),
            patch.object(skills, "_get_global_target_dirs", return_value=[global_dir]),
        ):
            assert skills.are_skills_installed() is True

    @pytest.mark.parametrize("error", [OSError("boom"), RuntimeError("no home")])
    def test_returns_false_when_target_resolution_errors(
        self, error: Exception
    ) -> None:
        """Returns False if target directories cannot be determined.

        ``RuntimeError`` is included because ``Path.home()`` raises it when the
        home directory cannot be resolved.
        """
        with (
            patch.object(skills, "_find_project_root", side_effect=error),
            patch.object(skills, "_get_global_target_dirs", return_value=[]),
        ):
            assert skills.are_skills_installed() is False

    def test_still_checks_project_dirs_when_global_resolution_errors(
        self, tmp_path: Path
    ) -> None:
        """Uses already-collected project dirs even if global lookup fails.

        Resolving the global target dirs can raise (e.g. ``Path.home()`` on an
        unusual filesystem). The already-collected project dirs must still be
        checked so an installed skill is detected.
        """
        project_dir = tmp_path / "project" / ".agents" / "skills"
        (project_dir / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

        with (
            patch.object(skills, "_find_project_root", return_value=tmp_path),
            patch.object(
                skills, "_get_project_target_dirs", return_value=[project_dir]
            ),
            patch.object(
                skills, "_get_global_target_dirs", side_effect=OSError("no home")
            ),
        ):
            assert skills.are_skills_installed() is True

    def test_still_checks_global_dirs_when_project_root_resolution_errors(
        self, tmp_path: Path
    ) -> None:
        """Uses global dirs even if project root lookup fails."""
        global_dir = tmp_path / "home" / ".agents" / "skills"
        (global_dir / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

        with (
            patch.object(skills, "_find_project_root", side_effect=OSError("no cwd")),
            patch.object(skills, "_get_global_target_dirs", return_value=[global_dir]),
        ):
            assert skills.are_skills_installed() is True

    def test_still_checks_global_dirs_when_project_target_resolution_errors(
        self, tmp_path: Path
    ) -> None:
        """Uses global dirs even if project target lookup fails."""
        global_dir = tmp_path / "home" / ".agents" / "skills"
        (global_dir / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

        with (
            patch.object(skills, "_find_project_root", return_value=tmp_path),
            patch.object(
                skills, "_get_project_target_dirs", side_effect=OSError("no home")
            ),
            patch.object(skills, "_get_global_target_dirs", return_value=[global_dir]),
        ):
            assert skills.are_skills_installed() is True


@pytest.mark.parametrize(
    ("system", "headless", "hide_welcome", "installed", "expected"),
    [
        pytest.param("linux", False, False, False, True, id="linux_not_headless"),
        pytest.param("darwin", True, False, False, True, id="headless_off_linux"),
        pytest.param("linux", True, False, False, False, id="headless_on_linux"),
        pytest.param("emscripten", False, False, False, False, id="pyodide"),
        pytest.param("darwin", False, True, False, False, id="welcome_hidden"),
        pytest.param("darwin", False, False, True, False, id="installed"),
    ],
)
def test_should_recommend_skills_in_console(
    system: str, headless: bool, hide_welcome: bool, installed: bool, expected: bool
) -> None:
    """The console tip reaches headless runs, which is how agents start apps,
    except on Linux, where a headless run is most likely a deployed app."""
    options = {"server.headless": headless, "logger.hideWelcomeMessage": hide_welcome}

    with (
        patch("streamlit.config.get_option", side_effect=options.__getitem__),
        patch("streamlit.env_util.IS_LINUX_OR_BSD", system == "linux"),
        patch("streamlit.env_util.IS_EMSCRIPTEN", system == "emscripten"),
        patch.object(skills, "are_skills_installed", return_value=installed),
    ):
        assert skills.should_recommend_skills_in_console() is expected


class TestInstallCompleteness:
    """Tests for the four states _install_completeness reports."""

    @pytest.mark.parametrize(
        ("agents_installed", "claude_installed", "expected"),
        [
            (False, False, "absent"),
            (True, False, "partial"),
            (False, True, "partial"),
            (True, True, "complete"),
        ],
        ids=["absent", "partial", "partial_claude_only", "complete"],
    )
    def test_completeness_from_agents_and_claude_combinations(
        self,
        tmp_path: Path,
        agents_installed: bool,
        claude_installed: bool,
        expected: str,
    ) -> None:
        """Absent, partial, and complete are distinguished, not collapsed to bool.

        Only ``partial`` (our install missing one of its own targets) should
        reopen the nudge. Either half missing counts: .agents without .claude is
        the common case, and the reverse is the mirror image.
        """
        agents_dir = tmp_path / "home" / ".agents" / "skills"
        claude_dir = tmp_path / "home" / ".claude" / "skills"
        for target, installed in (
            (agents_dir, agents_installed),
            (claude_dir, claude_installed),
        ):
            if installed:
                (target / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

        with (
            patch.object(skills, "_find_project_root", side_effect=OSError),
            patch.object(
                skills, "_get_global_target_dirs", return_value=[agents_dir, claude_dir]
            ),
        ):
            assert skills._install_completeness() == expected

    def test_complete_project_is_not_masked_by_a_partial_global(
        self, tmp_path: Path
    ) -> None:
        """Either scope being complete is enough, not both.

        The mirror of ``test_complete_global_is_not_masked_by_a_partial_project``,
        which only covers this through ``are_skills_installed``. Pinned here too,
        so a change requiring *both* scopes is caught at the function that decides
        it rather than one layer up.
        """
        project_agents = tmp_path / "project" / ".agents" / "skills"
        project_claude = tmp_path / "project" / ".claude" / "skills"
        for target in (project_agents, project_claude):
            (target / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)
        # Global scope is half-installed, so on its own it would report partial.
        global_agents = tmp_path / "home" / ".agents" / "skills"
        (global_agents / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)
        global_claude = tmp_path / "home" / ".claude" / "skills"

        with (
            patch.object(
                skills, "_find_project_root", return_value=tmp_path / "project"
            ),
            patch.object(
                skills,
                "_get_project_target_dirs",
                return_value=[project_agents, project_claude],
            ),
            patch.object(
                skills,
                "_get_global_target_dirs",
                return_value=[global_agents, global_claude],
            ),
        ):
            assert skills._install_completeness() == "complete"

    @_needs_permission_bits
    def test_targets_we_cannot_read_at_all_are_unknown_not_absent(
        self, tmp_path: Path
    ) -> None:
        """No readable target anywhere means we learned nothing, so say so.

        Dropping unreadable targets is right per scope, but if *every* target is
        unreadable the drop empties the evidence and "absent" would be an answer
        drawn purely from a permissions error. Marker detection cannot see into
        those directories either, so both surfaces would then pester a
        correctly-installed user on every rerun.
        """
        agents_dir = tmp_path / "home" / ".agents" / "skills"
        claude_dir = tmp_path / "home" / ".claude" / "skills"
        for target in (agents_dir, claude_dir):
            (target / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

        with (
            patch.object(skills, "_find_project_root", side_effect=OSError),
            patch.object(
                skills, "_get_global_target_dirs", return_value=[agents_dir, claude_dir]
            ),
            _unreadable(agents_dir, claude_dir),
        ):
            assert skills._install_completeness() == "unknown"

    @_needs_permission_bits
    def test_one_readable_scope_still_reports_absent(self, tmp_path: Path) -> None:
        """An unreadable scope does not turn a genuinely empty one into unknown.

        The project targets answer "no skill here", and an install into them
        would work, so there is something to recommend - unlike the case above.
        """
        project_dir = tmp_path / "project" / ".agents" / "skills"
        project_dir.mkdir(parents=True)
        global_dir = tmp_path / "home" / ".agents" / "skills"
        (global_dir / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

        with (
            patch.object(skills, "_find_project_root", return_value=tmp_path),
            patch.object(
                skills, "_get_project_target_dirs", return_value=[project_dir]
            ),
            patch.object(skills, "_get_global_target_dirs", return_value=[global_dir]),
            _unreadable(global_dir),
        ):
            assert skills._install_completeness() == "absent"

    def test_unresolvable_targets_stay_absent(self) -> None:
        """No target dirs at all is still absent, not unknown.

        Deliberately narrower than the unknown case: there we know where to look
        and cannot, here we never got that far, and an install may well succeed
        once whatever broke the lookup clears.
        """
        with (
            patch.object(skills, "_find_project_root", side_effect=OSError),
            patch.object(skills, "_get_global_target_dirs", return_value=[]),
        ):
            assert skills._install_completeness() == "absent"

    def test_resolves_the_project_root_from_app_dir(self, tmp_path: Path) -> None:
        """``app_dir`` picks the project root an install from that app would use.

        The nudge passes the running app's directory, so the completeness check
        has to look at the same tree the one-click install writes to.
        """
        app_dir = tmp_path / "project" / "pages"
        app_dir.mkdir(parents=True)

        with (
            patch.object(
                skills, "_find_project_root", return_value=tmp_path
            ) as mock_find_root,
            patch.object(skills, "_get_project_target_dirs", return_value=[]),
            patch.object(skills, "_get_global_target_dirs", return_value=[]),
        ):
            assert skills._install_completeness(str(app_dir)) == "absent"

        mock_find_root.assert_called_once_with(app_dir)


class TestInstallSkillSymlink:
    """Tests for _install_skill_symlink."""

    def test_creates_symlink(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Creates a symlink to the source skill directory."""
        _skip_if_symlinks_not_supported(tmp_path)
        target_dir = tmp_path / "project" / ".agents" / "skills"
        result = skills._InstallResult()

        with patch("pathlib.Path.cwd", return_value=tmp_path / "project"):
            success = skills._install_skill_symlink(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        target = target_dir / "developing-with-streamlit"
        assert success
        assert target.is_symlink()
        assert (
            target.resolve()
            == (mock_source_skills_dir / "developing-with-streamlit").resolve()
        )
        assert ".agents/skills/developing-with-streamlit" in result.installed

    def test_reports_up_to_date_for_existing_correct_symlink(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Reports 'up to date' for existing symlink pointing to same source."""
        _skip_if_symlinks_not_supported(tmp_path)
        target_dir = tmp_path / "project" / ".agents" / "skills"
        target_dir.mkdir(parents=True)
        target = target_dir / "developing-with-streamlit"
        source = mock_source_skills_dir / "developing-with-streamlit"
        target.symlink_to(os.path.relpath(source, target.parent))

        result = skills._InstallResult()
        with patch("pathlib.Path.cwd", return_value=tmp_path / "project"):
            success = skills._install_skill_symlink(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert success
        assert ".agents/skills/developing-with-streamlit" in result.up_to_date
        assert len(result.installed) == 0

    def test_skips_existing_regular_file(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Skips and reports conflict for existing regular file."""
        target_dir = tmp_path / "project" / ".agents" / "skills"
        target_dir.mkdir(parents=True)
        target = target_dir / "developing-with-streamlit"
        target.write_text("user file", encoding="utf-8")

        result = skills._InstallResult()
        with patch("pathlib.Path.cwd", return_value=tmp_path / "project"):
            success = skills._install_skill_symlink(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert success
        assert any("existing file or directory" in s for s in result.skipped)
        assert len(result.installed) == 0

    def test_skips_existing_directory(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Skips and reports conflict for existing directory."""
        target_dir = tmp_path / "project" / ".agents" / "skills"
        target_dir.mkdir(parents=True)
        target = target_dir / "developing-with-streamlit"
        target.mkdir()

        result = skills._InstallResult()
        with patch("pathlib.Path.cwd", return_value=tmp_path / "project"):
            success = skills._install_skill_symlink(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert success
        assert any("existing file or directory" in s for s in result.skipped)
        assert len(result.installed) == 0

    def test_replaces_broken_streamlit_owned_symlink(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Replaces broken symlinks that appear to be Streamlit-owned."""
        _skip_if_symlinks_not_supported(tmp_path)
        target_dir = tmp_path / "project" / ".agents" / "skills"
        target_dir.mkdir(parents=True)
        target = target_dir / "developing-with-streamlit"
        # Create a broken symlink pointing to a Streamlit-like path
        target.symlink_to("../../old-env/.agents/skills/developing-with-streamlit")

        result = skills._InstallResult()
        with patch("pathlib.Path.cwd", return_value=tmp_path / "project"):
            success = skills._install_skill_symlink(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert success
        assert target.is_symlink()
        assert ".agents/skills/developing-with-streamlit" in result.installed
        # The replacement must RESOLVE to the real source, not recreate a
        # still-dangling link that reuses the old (broken) target string.
        assert (
            target.resolve()
            == (mock_source_skills_dir / "developing-with-streamlit").resolve()
        )


class TestInstallSkillCopy:
    """Tests for _install_skill_copy."""

    def test_copies_skill_directory(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Copies skill directory to target location."""
        target_dir = tmp_path / "target" / "skills"
        result = skills._InstallResult()

        with patch("pathlib.Path.home", return_value=tmp_path):
            skills._install_skill_copy(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        target = target_dir / "developing-with-streamlit"
        assert target.is_dir()
        assert (target / "SKILL.md").is_file()
        assert len(result.installed) == 1

    def test_reports_up_to_date_for_matching_directory(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Reports up to date when copied skill matches source."""
        target_dir = tmp_path / "target" / "skills"
        target = target_dir / "developing-with-streamlit"
        target.mkdir(parents=True)
        (target / "SKILL.md").write_text("# Test Skill\n", encoding="utf-8")

        result = skills._InstallResult()
        with patch("pathlib.Path.home", return_value=tmp_path):
            skills._install_skill_copy(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert len(result.installed) == 0
        assert len(result.up_to_date) == 1

    def test_replaces_existing_directory_with_skill_name(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Replaces existing directory with skill name."""
        target_dir = tmp_path / "target" / "skills"
        target_dir.mkdir(parents=True)
        target = target_dir / "developing-with-streamlit"
        target.mkdir()
        (target / "user-file.txt").write_text("user content", encoding="utf-8")

        result = skills._InstallResult()
        with patch("pathlib.Path.home", return_value=tmp_path):
            skills._install_skill_copy(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert len(result.installed) == 1
        assert (target / "SKILL.md").is_file()
        # Old user file should be gone after replacement
        assert not (target / "user-file.txt").exists()

    def test_replaces_existing_directory_with_different_content(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Replaces existing directory even with different content."""
        target_dir = tmp_path / "target" / "skills"
        target_dir.mkdir(parents=True)
        target = target_dir / "developing-with-streamlit"
        target.mkdir()
        (target / "old-file.txt").write_text("old content", encoding="utf-8")

        result = skills._InstallResult()
        with patch("pathlib.Path.home", return_value=tmp_path):
            skills._install_skill_copy(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert len(result.installed) == 1
        assert (target / "SKILL.md").is_file()
        assert not (target / "old-file.txt").exists()

    def test_skips_existing_regular_file(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Skips when target is a regular file (not directory)."""
        target_dir = tmp_path / "target" / "skills"
        target_dir.mkdir(parents=True)
        target = target_dir / "developing-with-streamlit"
        target.write_text("some file content", encoding="utf-8")

        result = skills._InstallResult()
        with patch("pathlib.Path.home", return_value=tmp_path):
            skills._install_skill_copy(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert any("existing file" in s for s in result.skipped)
        # Original file should be preserved
        assert target.is_file()
        assert target.read_text() == "some file content"


class TestIsStreamlitOwnedSymlink:
    """Tests for _is_streamlit_owned_symlink."""

    def test_returns_true_for_symlink_with_skill_name(self, tmp_path: Path) -> None:
        """Returns True for symlinks named developing-with-streamlit."""
        _skip_if_symlinks_not_supported(tmp_path)
        target = tmp_path / "target"
        target.mkdir()
        link = tmp_path / "developing-with-streamlit"
        link.symlink_to(target)

        assert skills._is_streamlit_owned_symlink(link, {"developing-with-streamlit"})

    def test_returns_false_for_symlink_with_different_name(
        self, tmp_path: Path
    ) -> None:
        """Returns False for symlinks with a different name."""
        _skip_if_symlinks_not_supported(tmp_path)
        target = tmp_path / "target"
        target.mkdir()
        link = tmp_path / "other-skill"
        link.symlink_to(target)

        assert not skills._is_streamlit_owned_symlink(
            link, {"developing-with-streamlit"}
        )

    def test_returns_true_for_symlink_in_bundled_set(self, tmp_path: Path) -> None:
        """Returns True for symlinks whose name is in the bundled skill set."""
        _skip_if_symlinks_not_supported(tmp_path)
        target = tmp_path / "target"
        target.mkdir()
        link = tmp_path / "my-custom-skill"
        link.symlink_to(target)

        # When the skill name is in the bundled set, it should return True
        assert skills._is_streamlit_owned_symlink(
            link, {"developing-with-streamlit", "my-custom-skill"}
        )

    def test_returns_false_for_non_symlink(self, tmp_path: Path) -> None:
        """Returns False for regular files or directories."""
        regular_file = tmp_path / "developing-with-streamlit"
        regular_file.write_text("content", encoding="utf-8")

        assert not skills._is_streamlit_owned_symlink(
            regular_file, {"developing-with-streamlit"}
        )


class TestInstallSkillsCli:
    """Integration tests for the `streamlit skills` CLI command."""

    def test_skills_command_exists(self, runner: CliRunner) -> None:
        """The 'skills' command is registered."""
        result = runner.invoke(cli.main, ["skills", "--help"])
        assert result.exit_code == 0
        assert "Install Streamlit AI-agent skills" in result.output

    def test_skills_help_shows_global_option(self, runner: CliRunner) -> None:
        """The --global option is documented in help."""
        result = runner.invoke(cli.main, ["skills", "--help"])
        assert result.exit_code == 0
        assert "--global" in result.output
        assert "Install globally" in result.output

    def test_skills_yes_flag_skips_prompts(
        self, runner: CliRunner, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """The --yes flag skips all confirmation prompts."""
        _skip_if_symlinks_not_supported(tmp_path)
        project_dir = tmp_path / "project"
        project_dir.mkdir()
        (project_dir / ".git").mkdir()

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = runner.invoke(cli.main, ["skills", "--yes"])

        assert result.exit_code == 0
        assert "Installed:" in result.output

    def test_skills_global_flag_triggers_global_install(
        self, runner: CliRunner, tmp_path: Path, mock_meta_skill_dir: Path
    ) -> None:
        """The --global flag triggers global installation mode."""
        home = tmp_path / "home"
        home.mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
        ):
            result = runner.invoke(cli.main, ["skills", "--global", "--yes"])

        assert result.exit_code == 0
        assert "Successfully installed globally" in result.output

    def test_skills_fails_without_tty_and_no_yes_flag(
        self, runner: CliRunner, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Fails in non-interactive mode without --yes."""
        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch("sys.stdin.isatty", return_value=False),
        ):
            result = runner.invoke(cli.main, ["skills"])

        assert result.exit_code != 0
        assert "Non-interactive" in result.output

    def test_skills_fails_when_no_skills_found(
        self, runner: CliRunner, tmp_path: Path
    ) -> None:
        """Fails when no installable skills are found."""
        empty_source = tmp_path / "empty"
        empty_source.mkdir()

        with patch.object(skills, "_get_source_skills_dir", return_value=empty_source):
            result = runner.invoke(cli.main, ["skills", "--yes"])

        assert result.exit_code != 0
        assert "No installable skills found" in result.output

    def test_skills_fails_when_source_dir_missing(
        self, runner: CliRunner, tmp_path: Path
    ) -> None:
        """Fails when bundled skills directory doesn't exist."""
        missing = tmp_path / "nonexistent"
        with patch.object(skills, "_get_source_skills_dir", return_value=missing):
            result = runner.invoke(cli.main, ["skills", "--yes"])

        assert result.exit_code != 0
        assert "not found" in result.output
        # The absolute server path must not leak into the error (the same message
        # is shown verbatim in the in-app nudge toast).
        assert str(missing) not in result.output

    def test_skills_installs_to_agents_skills(
        self, runner: CliRunner, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Installs skills to .agents/skills/ directory."""
        _skip_if_symlinks_not_supported(tmp_path)
        project_dir = tmp_path / "project"
        project_dir.mkdir()

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = runner.invoke(cli.main, ["skills", "--yes"])

        assert result.exit_code == 0
        target = project_dir / ".agents" / "skills" / "developing-with-streamlit"
        assert target.is_symlink()
        assert "Recommended .gitignore snippet" in result.output

    def test_skills_also_installs_to_claude_when_detected(
        self, runner: CliRunner, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Also installs to .claude/skills/ when ~/.claude exists."""
        _skip_if_symlinks_not_supported(tmp_path)
        project_dir = tmp_path / "project"
        project_dir.mkdir()
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=home),
            # ~/.claude above says Claude Code is present; pin it so the
            # .claude target does not depend on the machine's PATH.
            patch.object(skills, "_is_claude_code_present", return_value=True),
        ):
            result = runner.invoke(cli.main, ["skills", "--yes"])

        assert result.exit_code == 0
        assert (
            project_dir / ".agents" / "skills" / "developing-with-streamlit"
        ).is_symlink()
        assert (
            project_dir / ".claude" / "skills" / "developing-with-streamlit"
        ).is_symlink()

    def test_skills_falls_back_to_global_when_symlinks_not_supported(
        self, runner: CliRunner, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Falls back to global mode before creating project links."""
        project_dir = tmp_path / "project"
        project_dir.mkdir()

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch.object(
                skills, "_symlink_blocker", return_value="symlinks_unsupported"
            ),
            patch.object(skills, "_install_global_skills") as install_global_skills,
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = runner.invoke(cli.main, ["skills", "--yes"])

        assert result.exit_code == 0
        assert "Symlinks not supported" in result.output
        install_global_skills.assert_called_once_with(yes=True)
        assert not (
            project_dir / ".agents" / "skills" / "developing-with-streamlit"
        ).exists()

    def test_skills_rerun_reports_up_to_date(
        self, runner: CliRunner, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Re-running the command reports skills as up to date."""
        _skip_if_symlinks_not_supported(tmp_path)
        project_dir = tmp_path / "project"
        project_dir.mkdir()

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            # First run
            runner.invoke(cli.main, ["skills", "--yes"])
            # Second run
            result = runner.invoke(cli.main, ["skills", "--yes"])

        assert result.exit_code == 0
        assert "Up to date:" in result.output

    def test_skills_global_installs_to_home_dirs(
        self, runner: CliRunner, tmp_path: Path, mock_meta_skill_dir: Path
    ) -> None:
        """Global install copies the meta-skill to home directories."""
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
            # ~/.claude above says Claude Code is present; pin it so the
            # .claude target does not depend on the machine's PATH.
            patch.object(skills, "_is_claude_code_present", return_value=True),
        ):
            result = runner.invoke(cli.main, ["skills", "-g", "-y"])

        assert result.exit_code == 0
        agents_skill = home / ".agents" / "skills" / "developing-with-streamlit"
        claude_skill = home / ".claude" / "skills" / "developing-with-streamlit"
        assert agents_skill.is_dir()
        assert claude_skill.is_dir()
        # The version-agnostic meta-skill (SKILL.md + scripts/discover.py) is what
        # lands globally — not the version-matched content skill.
        assert (agents_skill / "SKILL.md").is_file()
        assert (agents_skill / "scripts" / "discover.py").is_file()
        assert (claude_skill / "scripts" / "discover.py").is_file()

    def test_skills_global_rerun_reports_up_to_date(
        self, runner: CliRunner, tmp_path: Path, mock_meta_skill_dir: Path
    ) -> None:
        """Global install reports up to date when managed copy is unchanged."""
        home = tmp_path / "home"
        home.mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
        ):
            runner.invoke(cli.main, ["skills", "-g", "-y"])
            result = runner.invoke(cli.main, ["skills", "-g", "-y"])

        assert result.exit_code == 0
        assert "Up to date:" in result.output


class TestPromptInstallMode:
    """Tests for _prompt_install_mode."""

    @pytest.mark.parametrize(
        ("user_input", "expected"),
        [
            ("p", "project"),
            ("project", "project"),
            ("", "project"),
            ("g", "global"),
            ("global", "global"),
        ],
        ids=["p", "project", "empty-default", "g", "global"],
    )
    def test_accepts_valid_input(self, user_input: str, expected: str) -> None:
        """Accepts valid inputs and maps to correct mode."""
        with patch("click.prompt", return_value=user_input):
            result = skills._prompt_install_mode()
        assert result == expected


class TestConfirmProjectInstallation:
    """Tests for _confirm_project_installation."""

    def test_returns_false_when_user_declines(self, tmp_path: Path) -> None:
        """Returns False when user declines installation."""
        with patch("click.confirm", return_value=False):
            result = skills._confirm_project_installation(
                project_root=tmp_path,
                skills=["test-skill"],
                target_dirs=[tmp_path / ".agents" / "skills"],
            )
        assert result is False

    def test_returns_true_when_user_confirms(self, tmp_path: Path) -> None:
        """Returns True when user confirms installation."""
        with patch("click.confirm", return_value=True):
            result = skills._confirm_project_installation(
                project_root=tmp_path,
                skills=["test-skill"],
                target_dirs=[tmp_path / ".agents" / "skills"],
            )
        assert result is True


class TestConfirmGlobalInstallation:
    """Tests for _confirm_global_installation."""

    def test_returns_false_when_user_declines(self, tmp_path: Path) -> None:
        """Returns False when user declines installation."""
        with (
            patch("click.confirm", return_value=False),
            patch("pathlib.Path.home", return_value=tmp_path),
        ):
            result = skills._confirm_global_installation(
                target_dirs=[tmp_path / ".agents" / "skills"],
            )
        assert result is False


class TestInstallProjectSkillsConflicts:
    """Tests for conflicts in project skills installation."""

    def test_raises_when_all_skills_skipped_due_to_conflicts(
        self, runner: CliRunner, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Raises ClickException when all skills are skipped due to conflicts."""
        _skip_if_symlinks_not_supported(tmp_path)
        project_dir = tmp_path / "project"
        project_dir.mkdir()

        # Create conflicting user directory that will cause skip
        conflict_dir = project_dir / ".agents" / "skills" / "developing-with-streamlit"
        conflict_dir.mkdir(parents=True)
        (conflict_dir / "user-file.txt").write_text("user content", encoding="utf-8")

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
            # Pin Claude Code as absent so .agents/skills is the only target and
            # "all skills skipped" is actually what this exercises.
            patch.object(skills, "_is_claude_code_present", return_value=False),
        ):
            result = runner.invoke(cli.main, ["skills", "--yes"])

        assert result.exit_code != 0
        # The error names the specific conflicting path, not a vague "conflicts".
        assert ".agents/skills/developing-with-streamlit" in result.output
        assert "already exist" in result.output


class TestInstallProjectSkillsCancellation:
    """Tests for installation cancellation."""

    def test_project_install_cancelled_by_user(
        self, runner: CliRunner, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Returns early when user declines confirmation."""
        _skip_if_symlinks_not_supported(tmp_path)
        project_dir = tmp_path / "project"
        project_dir.mkdir()

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
            patch.object(skills, "sys") as mock_sys,
            patch.object(skills, "_prompt_install_mode", return_value="project"),
            patch.object(skills, "_confirm_project_installation", return_value=False),
        ):
            mock_sys.stdin.isatty.return_value = True
            result = runner.invoke(cli.main, ["skills"])

        assert result.exit_code == 1
        assert "Installation cancelled" in result.output
        assert not (
            project_dir / ".agents" / "skills" / "developing-with-streamlit"
        ).exists()


class TestSkillCopyMatches:
    """Tests for _skill_copy_matches."""

    def test_returns_false_when_target_missing(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Returns False when target directory doesn't exist."""
        source = mock_source_skills_dir / "developing-with-streamlit"
        target = tmp_path / "nonexistent"

        assert not skills._skill_copy_matches(source, target)

    def test_returns_false_when_files_differ(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Returns False when file contents differ."""
        source = mock_source_skills_dir / "developing-with-streamlit"
        target = tmp_path / "developing-with-streamlit"
        target.mkdir(parents=True)
        # Create file with different content
        (target / "SKILL.md").write_text("# Different Content\n", encoding="utf-8")

        assert not skills._skill_copy_matches(source, target)

    def test_returns_false_when_files_missing(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Returns False when target is missing files from source."""
        source = mock_source_skills_dir / "developing-with-streamlit"
        target = tmp_path / "developing-with-streamlit"
        target.mkdir(parents=True)
        # Don't create SKILL.md, leaving it missing

        assert not skills._skill_copy_matches(source, target)


class TestInstallSkillCopyEdgeCases:
    """Additional edge case tests for _install_skill_copy."""

    def test_replaces_existing_symlink_with_skill_name(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Replaces existing symlinks named developing-with-streamlit."""
        _skip_if_symlinks_not_supported(tmp_path)
        target_dir = tmp_path / "target" / "skills"
        target_dir.mkdir(parents=True)
        target = target_dir / "developing-with-streamlit"
        # Create symlink pointing to unrelated location
        unrelated = tmp_path / "unrelated"
        unrelated.mkdir()
        target.symlink_to(unrelated)

        result = skills._InstallResult()
        with patch("pathlib.Path.home", return_value=tmp_path):
            skills._install_skill_copy(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert len(result.installed) == 1
        assert target.is_dir()
        assert (target / "SKILL.md").is_file()

    def test_reports_copy_failure(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Reports error when copy operation fails."""
        target_dir = tmp_path / "target" / "skills"
        result = skills._InstallResult()

        with (
            patch("pathlib.Path.home", return_value=tmp_path),
            patch.object(skills.shutil, "copytree", side_effect=OSError("Disk full")),
        ):
            skills._install_skill_copy(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert any("copy failed" in s for s in result.errored)
        # A write failure must land in ``errored``, never ``skipped`` - otherwise
        # the caller labels it reason="conflict".
        assert not result.skipped

    def test_preserves_existing_directory_on_copy_failure(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Preserves existing directory when copy to temp fails."""
        target_dir = tmp_path / "target" / "skills"
        target_dir.mkdir(parents=True)
        target = target_dir / "developing-with-streamlit"
        target.mkdir()
        (target / "SKILL.md").write_text("# Old version\n", encoding="utf-8")

        result = skills._InstallResult()

        with (
            patch("pathlib.Path.home", return_value=tmp_path),
            patch.object(skills.shutil, "copytree", side_effect=OSError("Disk full")),
        ):
            skills._install_skill_copy(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        # Original should be preserved with old content
        assert target.is_dir()
        assert (target / "SKILL.md").read_text() == "# Old version\n"
        assert any("copy failed" in s for s in result.errored)
        assert not result.skipped

    def test_reports_mkdir_failure_as_error(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """A permission error creating the target dir is an error, not a skip.

        Regression: the mkdir/existence checks ran outside the copy try/except,
        so a permission-denied mkdir escaped as an uncaught OSError (which the
        handler could only classify as 'unknown'). It must land in ``errored``
        so it maps to reason='write_failed'.
        """
        target_dir = tmp_path / "target" / "skills"
        result = skills._InstallResult()

        with (
            patch("pathlib.Path.home", return_value=tmp_path),
            patch.object(
                skills.Path, "mkdir", side_effect=OSError("Permission denied")
            ),
        ):
            skills._install_skill_copy(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert result.errored
        assert not result.skipped
        assert not result.installed


class TestInstallSkillSymlinkEdgeCases:
    """Additional edge case tests for _install_skill_symlink."""

    def test_replaces_existing_symlink_with_skill_name(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Replaces existing symlinks named developing-with-streamlit."""
        _skip_if_symlinks_not_supported(tmp_path)
        target_dir = tmp_path / "project" / ".agents" / "skills"
        target_dir.mkdir(parents=True)
        target = target_dir / "developing-with-streamlit"
        # Create symlink pointing to unrelated location
        unrelated = tmp_path / "unrelated"
        unrelated.mkdir()
        target.symlink_to(unrelated)

        result = skills._InstallResult()
        with patch("pathlib.Path.cwd", return_value=tmp_path / "project"):
            success = skills._install_skill_symlink(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert success
        assert len(result.installed) == 1
        assert target.is_symlink()
        # The replacement resolves to the real source, not the unrelated dir.
        assert (
            target.resolve()
            == (mock_source_skills_dir / "developing-with-streamlit").resolve()
        )

    def test_returns_false_when_symlink_creation_fails(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Returns False when symlink creation raises OSError."""
        target_dir = tmp_path / "project" / ".agents" / "skills"
        result = skills._InstallResult()

        with (
            patch("pathlib.Path.cwd", return_value=tmp_path / "project"),
            patch("pathlib.Path.symlink_to", side_effect=OSError("Permission denied")),
        ):
            success = skills._install_skill_symlink(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert not success

    def test_returns_false_when_prework_fails_for_fallback(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """A filesystem error in the symlink PRE-work returns False (-> fallback).

        The mkdir / existence-check / unlink steps used to run outside the guard, so
        an OSError there escaped as a hard write_failed and bypassed the
        symlink->global fallback. Whatever stops us laying the symlink, the caller
        should get the chance to fall back to a global copy.
        """
        target_dir = tmp_path / "project" / ".agents" / "skills"
        result = skills._InstallResult()

        with (
            patch("pathlib.Path.cwd", return_value=tmp_path / "project"),
            patch.object(
                skills.Path, "mkdir", side_effect=OSError("Permission denied")
            ),
        ):
            success = skills._install_skill_symlink(
                "developing-with-streamlit",
                mock_source_skills_dir,
                target_dir,
                result,
                {"developing-with-streamlit"},
            )

        assert not success
        assert not result.errored
        assert not result.installed


class TestPromptInstallModeRetry:
    """Tests for _prompt_install_mode retry behavior."""

    def test_retries_on_invalid_then_accepts_valid(self) -> None:
        """Reprompts on invalid input until valid input is given."""
        # First return invalid, then valid
        with patch("click.prompt", side_effect=["invalid", "x", "p"]):
            result = skills._prompt_install_mode()
        assert result == "project"


class TestGlobalInstallationCancellation:
    """Tests for global installation cancellation."""

    def test_global_install_cancelled_by_user(
        self, runner: CliRunner, tmp_path: Path
    ) -> None:
        """Returns early when user declines global installation."""
        home = tmp_path / "home"
        home.mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(skills, "sys") as mock_sys,
            patch.object(skills, "_prompt_install_mode", return_value="global"),
            patch.object(skills, "_confirm_global_installation", return_value=False),
        ):
            mock_sys.stdin.isatty.return_value = True
            result = runner.invoke(cli.main, ["skills"])

        assert result.exit_code == 1
        assert "Installation cancelled" in result.output


class TestGlobalInstallationConflicts:
    """Tests for global installation conflicts."""

    def test_raises_when_all_targets_skipped(
        self, runner: CliRunner, tmp_path: Path, mock_meta_skill_dir: Path
    ) -> None:
        """Raises ClickException when all targets are skipped due to conflicts."""
        home = tmp_path / "home"
        home.mkdir(parents=True)

        # Create conflicting regular file (not directory - directories are replaced)
        skills_dir = home / ".agents" / "skills"
        skills_dir.mkdir(parents=True)
        conflict_file = skills_dir / "developing-with-streamlit"
        conflict_file.write_text("existing file content", encoding="utf-8")

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
            # Pin Claude Code as absent so .agents/skills is the only target and
            # "all targets skipped" is actually what this exercises.
            patch.object(skills, "_is_claude_code_present", return_value=False),
        ):
            result = runner.invoke(cli.main, ["skills", "--global", "--yes"])

        assert result.exit_code != 0
        # The error names the specific conflicting path, not a vague "conflicts".
        assert ".agents/skills/developing-with-streamlit" in result.output
        assert "already exist" in result.output

    def test_copy_failure_reports_write_failed_not_conflict(
        self, tmp_path: Path, mock_meta_skill_dir: Path
    ) -> None:
        """A filesystem copy failure raises reason='write_failed', not 'conflict'.

        An ``OSError`` during the global copy (permissions, disk space, locked dir)
        used to land in ``skipped`` and be labeled ``conflict``, so the nudge's
        failure telemetry misclassified write failures - the dominant residual
        Windows cause - as conflicts.
        """
        home = tmp_path / "home"
        home.mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
            patch.object(
                skills.shutil, "copytree", side_effect=OSError("Permission denied")
            ),
            pytest.raises(skills.InstallError) as exc,
        ):
            skills._install_global_skills(yes=True)

        assert exc.value.reason == "write_failed"
        # Must NOT be misclassified as a conflict.
        assert "already exist" not in exc.value.format_message()

    def test_reports_the_specific_write_cause_not_a_generic_failure(
        self, tmp_path: Path, mock_meta_skill_dir: Path
    ) -> None:
        """A permission error surfaces as write_denied, end to end.

        The point of the whole exercise: "a write failed" does not say what to do,
        while "permission denied" and "path too long" imply different fixes. The
        errno has to survive from the copy site out to the raised reason.
        """
        home = tmp_path / "home"
        home.mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
            patch.object(
                skills.shutil,
                "copytree",
                side_effect=OSError(errno.EACCES, "Permission denied"),
            ),
            pytest.raises(skills.InstallError) as exc,
        ):
            skills._install_global_skills(yes=True)

        assert exc.value.reason == "write_denied"

    def test_reports_the_authoritative_targets_cause_when_targets_disagree(
        self, tmp_path: Path, mock_meta_skill_dir: Path
    ) -> None:
        """Targets fail differently -> the authoritative target's cause wins.

        Both causes used to be pooled, so disagreement collapsed to the generic
        write_failed. Attributing the failure to the dir a detected harness actually
        reads is sharper: ~/.claude being out of disk is the fix to chase, while
        ~/.agents being denied is not why this user's agent has no skill. The
        no-guessing rule the pooled version protected still holds for the causes
        that do justify an error - see
        ``test_write_error_generalises_when_justifying_reasons_disagree``.
        """
        home = tmp_path / "home"
        # ~/.claude present -> _get_global_target_dirs yields two targets.
        (home / ".claude").mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
            patch.object(
                skills.shutil,
                "copytree",
                side_effect=_copytree_failing_at(
                    {
                        ".agents/skills": OSError(errno.EACCES, "Permission denied"),
                        ".claude/skills": OSError(errno.ENOSPC, "No space left"),
                    }
                ),
            ),
            # ~/.claude above says Claude Code is present; pin it so the
            # .claude target does not depend on the machine's PATH.
            patch.object(skills, "_is_claude_code_present", return_value=True),
            pytest.raises(skills.InstallError) as exc,
        ):
            skills._install_global_skills(yes=True)

        # ~/.claude (authoritative) ran out of space; ~/.agents was denied.
        assert exc.value.reason == "write_no_space"
        # Both failures are still named for the user, even though only one of them
        # decided the reason.
        message = exc.value.format_message()
        assert ".agents/skills" in message
        assert ".claude/skills" in message

    def test_partial_write_failure_reports_write_failed_not_success(
        self, tmp_path: Path, mock_meta_skill_dir: Path
    ) -> None:
        """One target succeeds, another OSErrors -> hard write_failed, not success.

        ``_get_global_target_dirs`` returns TWO targets when ``~/.claude`` exists. If
        ``~/.agents`` copies OK (result.installed non-empty) but ``~/.claude`` raises
        OSError (result.errored), the success branch used to win over the errored
        branch - so a half-installed system reported success and emitted no
        write_failed telemetry for exactly the locked-down cohort under study.

        This is the direction that must stay hard: ``~/.claude/skills`` is the
        authoritative target when Claude Code is detected, so failing it means the
        install reached no agent. The mirror case is deliberately NOT a failure - see
        ``test_best_effort_target_failure_still_reports_success``.
        """
        home = tmp_path / "home"
        # ~/.claude present -> _get_global_target_dirs yields both targets.
        (home / ".claude").mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
            # ~/.agents copies fine; ~/.claude (the authoritative target) fails.
            patch.object(
                skills.shutil,
                "copytree",
                side_effect=_copytree_failing_at(
                    {".claude/skills": OSError("Permission denied")}
                ),
            ),
            # ~/.claude above says Claude Code is present; pin it so the
            # .claude target does not depend on the machine's PATH.
            patch.object(skills, "_is_claude_code_present", return_value=True),
            pytest.raises(skills.InstallError) as exc,
        ):
            skills._install_global_skills(yes=True)

        assert exc.value.reason == "write_failed"
        # The message names only what failed, so this pins ~/.claude as the target
        # that did - it cannot pass by failing the best-effort dir instead, which
        # is the mirror case and must not raise at all.
        message = exc.value.format_message()
        assert ".claude/skills" in message
        assert ".agents/skills" not in message

    def test_best_effort_target_failure_still_reports_success(
        self, tmp_path: Path, mock_meta_skill_dir: Path
    ) -> None:
        """~/.claude copies, ~/.agents fails -> success, not a hard failure.

        The mirror of the test above, and the case it used to get wrong. Claude Code
        reads ``.claude/skills`` and ignores ``.agents/skills`` entirely, so this
        developer's agent has the skill and works; reporting failure told them
        otherwise. It gets worse once a partial install reopens the nudge, because
        the repair it offers fails on the same unwritable ~/.agents every time, with
        no way out.
        """
        home = tmp_path / "home"
        # ~/.claude present -> _get_global_target_dirs yields both targets.
        (home / ".claude").mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
            # Targets are ordered [.agents, .claude]: the best-effort one fails,
            # the authoritative one copies fine.
            patch.object(
                skills.shutil,
                "copytree",
                side_effect=[OSError(errno.EACCES, "Permission denied"), None],
            ),
            # ~/.claude above says Claude Code is present; pin it so the
            # .claude target does not depend on the machine's PATH.
            patch.object(skills, "_is_claude_code_present", return_value=True),
            patch.object(skills, "_LOGGER") as logger,
        ):
            result = skills._install_global_skills(yes=True)

        installed = [path.replace("\\", "/") for path in result.installed]
        errored = [path.replace("\\", "/") for path in result.errored]
        # It landed where Claude Code reads it, so the install stands.
        assert any(".claude/skills" in path for path in installed)
        # Not swallowed: the CLI summary still lists the failure, and the server log
        # records it for the in-app install, which has no terminal to print to.
        assert any(".agents/skills" in path for path in errored)
        assert logger.warning.called

    @pytest.mark.parametrize(
        ("claude_present", "expected_dir_name"),
        [(True, ".claude"), (False, ".agents")],
    )
    def test_authoritative_target_follows_claude_detection(
        self, tmp_path: Path, claude_present: bool, expected_dir_name: str
    ) -> None:
        """Authority follows the detected harness, not a fixed path.

        Claude Code is the only harness verified to read a dir we write, so when it
        is detected ``.claude/skills`` is what an install has to land. With nothing
        detected, ``.agents/skills`` is the only dir we write, so it carries
        authority by default - leaving none would turn every write failure into a
        silent success.
        """
        with (
            patch("pathlib.Path.home", return_value=tmp_path),
            patch.object(
                skills, "_is_claude_code_present", return_value=claude_present
            ),
        ):
            authoritative = skills._authoritative_global_target_dir()

            assert authoritative == tmp_path / expected_dir_name / "skills"
            # Whatever it names has to be a dir the installer actually writes,
            # or an install could never satisfy it.
            assert authoritative in skills._get_global_target_dirs()

    def test_write_error_generalises_when_justifying_reasons_disagree(self) -> None:
        """Disagreeing causes report the generic write_failed, not a guess.

        Only the backstop and direct callers reach this now that one authoritative
        target contributes at most one cause, but the rule still has to hold:
        claiming "permission denied" for a set that was half permissions and half
        disk-full would send whoever reads the telemetry after the wrong fix.
        """
        result = skills._InstallResult(
            errored=["~/.agents/skills/developing-with-streamlit"],
            write_reasons={"write_denied", "write_no_space"},
        )

        # Pooled and disagreeing -> generic.
        assert skills._write_error(result).reason == "write_failed"
        # An explicit single justifying cause wins over the pooled set.
        assert (
            skills._write_error(result, {"write_no_space"}).reason == "write_no_space"
        )


class TestInteractiveModeSelection:
    """Tests for interactive mode selection."""

    def test_interactive_selects_global_mode(
        self, runner: CliRunner, tmp_path: Path, mock_meta_skill_dir: Path
    ) -> None:
        """Interactive prompt can select global installation mode."""
        home = tmp_path / "home"
        home.mkdir(parents=True)

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(skills, "sys") as mock_sys,
            patch.object(skills, "_prompt_install_mode", return_value="global"),
            patch.object(skills, "_confirm_global_installation", return_value=True),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
        ):
            mock_sys.stdin.isatty.return_value = True
            result = runner.invoke(cli.main, ["skills"])

        assert result.exit_code == 0
        assert "Successfully installed globally" in result.output


class TestIsStreamlitOwnedSymlinkErrorPaths:
    """Tests for error handling in _is_streamlit_owned_symlink."""

    def test_handles_broken_symlink(self, tmp_path: Path) -> None:
        """Returns True for broken symlink with the correct name."""
        _skip_if_symlinks_not_supported(tmp_path)
        link = tmp_path / "developing-with-streamlit"
        # Create broken symlink
        link.symlink_to("../nonexistent/target")

        # Should return True based on name check
        assert skills._is_streamlit_owned_symlink(link, {"developing-with-streamlit"})


class TestAgentHarnessPresent:
    """Tests for the predicate the nudge gate and the install handler share."""

    @pytest.mark.parametrize(
        ("agents", "claude_present", "expected"),
        [
            (["claude"], False, True),
            ([], True, True),
            (["cursor"], True, True),
            ([], False, False),
        ],
        ids=["home-dir-harness", "path-only-claude", "both", "neither"],
    )
    def test_either_detector_is_enough(
        self, agents: list[str], claude_present: bool, expected: bool
    ) -> None:
        """Either detector alone answers yes; only both saying no is a no.

        Covered indirectly by the nudge and handler gates, but pinned here so a
        change to the ``or`` fails at the function that owns it.
        """
        with (
            patch.object(skills, "detect_installed_agents", return_value=agents),
            patch.object(
                skills, "_is_claude_code_present", return_value=claude_present
            ),
        ):
            assert skills.agent_harness_present() is expected


def _evaluate_nudge(
    tmp_path: Path,
    *,
    headless: bool = False,
    hide_welcome: bool = False,
    agents: tuple[str, ...] = ("claude",),
    claude_on_path: bool = False,
    installed_skills: tuple[str, ...] = (),
    completeness: str = "absent",
    marker_exists: bool = False,
    would_be_refused: bool = False,
) -> bool:
    """Run ``should_show_skills_nudge`` with the given conditions patched in."""
    return not _evaluate_nudge_reason(
        tmp_path,
        headless=headless,
        hide_welcome=hide_welcome,
        agents=agents,
        claude_on_path=claude_on_path,
        installed_skills=installed_skills,
        completeness=completeness,
        marker_exists=marker_exists,
        would_be_refused=would_be_refused,
    )


def _evaluate_nudge_reason(
    tmp_path: Path,
    *,
    headless: bool = False,
    hide_welcome: bool = False,
    agents: tuple[str, ...] = ("claude",),
    claude_on_path: bool = False,
    installed_skills: tuple[str, ...] = (),
    completeness: str = "absent",
    marker_exists: bool = False,
    would_be_refused: bool = False,
) -> str:
    """Run ``nudge_suppression_reason`` with the given conditions patched in.

    ``agents`` is the harness list from ``detect_installed_agents()``;
    ``claude_on_path`` pins ``_is_claude_code_present()``. The agent gate
    consults both, so they vary independently here.

    ``completeness`` defaults to ``absent`` to match ``installed_skills=()``.
    Pass it whenever ``installed_skills`` is non-empty: the two together decide
    the gate, and leaving the default describes a foreign-harness marker rather
    than an install of ours.
    """
    marker = tmp_path / ".skills_nudge_dismissed"
    if marker_exists:
        marker.touch()

    options = {"server.headless": headless, "logger.hideWelcomeMessage": hide_welcome}

    with (
        patch("streamlit.config.get_option", side_effect=options.__getitem__),
        patch.object(skills, "_nudge_dismissed_marker_path", return_value=marker),
        patch(
            "streamlit.web.skills.detect_installed_agents",
            return_value=list(agents),
        ),
        patch.object(skills, "_is_claude_code_present", return_value=claude_on_path),
        patch(
            "streamlit.web.skills.detect_installed_skills",
            return_value=list(installed_skills),
        ),
        # Patched for the same hermeticity reason as the probe below: left real,
        # this walks the developer's own project and home dirs.
        patch(
            "streamlit.web.skills._install_completeness",
            return_value=completeness,
        ),
        # Keep the gate hermetic: otherwise the conflict-aware suppression check
        # hits the real filesystem (a dev machine's ~/.claude makes .claude/skills
        # a real target) and may run the symlink probe.
        patch(
            "streamlit.web.skills._one_click_install_would_be_refused",
            return_value=would_be_refused,
        ),
    ):
        return skills.nudge_suppression_reason()


@pytest.mark.parametrize(
    ("conditions", "expected_reason"),
    [
        ({}, ""),
        ({"headless": True}, "headless"),
        ({"hide_welcome": True}, "welcome_hidden"),
        ({"marker_exists": True}, "dismissed"),
        ({"agents": (), "claude_on_path": False}, "no_agent"),
        # Claude on PATH alone is enough: that user gets a .claude/skills
        # target, so a "partial" install. Withholding the nudge here would leave
        # them nagged by the startup recommendation with no one-click repair.
        ({"agents": (), "claude_on_path": True, "completeness": "partial"}, ""),
        (
            {
                "installed_skills": ("home:claude:developing-with-streamlit",),
                "completeness": "complete",
            },
            "installed",
        ),
        # A marker plus an install we could not read is still an install: the
        # marker is the evidence, so report "installed" rather than the
        # could-not-tell reason below.
        (
            {
                "installed_skills": ("home:claude:developing-with-streamlit",),
                "completeness": "unknown",
            },
            "installed",
        ),
        ({"completeness": "unknown"}, "check_unreadable"),
        (
            {
                "installed_skills": ("home:agents:developing-with-streamlit",),
                "completeness": "partial",
            },
            "",
        ),
        ({"would_be_refused": True}, "conflict"),
    ],
)
def test_nudge_suppression_reason_maps_each_gate_to_its_code(
    tmp_path: Path, conditions: dict[str, Any], expected_reason: str
) -> None:
    """Each gate reports its own bounded reason code. These strings become
    telemetry labels (``skillsNudgeSuppressed:<reason>``), so pin them: a rename
    silently orphans the dashboard queries that split on them."""
    assert _evaluate_nudge_reason(tmp_path, **conditions) == expected_reason


def test_nudge_suppression_reason_gates_in_priority_order(tmp_path: Path) -> None:
    """With several gates tripped at once the earliest wins, so a session reports
    one reason rather than an arbitrary pick. Headless outranks a conflict: a
    deployed app was never a nudge candidate, and reporting the conflict there
    would pollute the metric this reason exists to make measurable."""
    assert (
        _evaluate_nudge_reason(tmp_path, headless=True, would_be_refused=True)
        == "headless"
    )


def test_should_show_skills_nudge_when_all_conditions_met(tmp_path: Path) -> None:
    """The nudge is recommended when an agent is present and skills are absent."""
    assert _evaluate_nudge(tmp_path) is True


def test_should_show_skills_nudge_hidden_when_headless(tmp_path: Path) -> None:
    """No nudge in headless mode (deployments, CI, SiS)."""
    assert _evaluate_nudge(tmp_path, headless=True) is False


def test_should_show_skills_nudge_hidden_when_welcome_message_hidden(
    tmp_path: Path,
) -> None:
    """No nudge when the welcome message is suppressed via config."""
    assert _evaluate_nudge(tmp_path, hide_welcome=True) is False


def test_should_show_skills_nudge_hidden_when_marker_exists(tmp_path: Path) -> None:
    """No nudge once the user has permanently dismissed it."""
    assert _evaluate_nudge(tmp_path, marker_exists=True) is False


def test_should_show_skills_nudge_hidden_when_no_agent(tmp_path: Path) -> None:
    """No nudge when no agent harness is detected on the system."""
    assert _evaluate_nudge(tmp_path, agents=(), claude_on_path=False) is False


def test_nudge_is_shown_when_claude_is_only_on_path(tmp_path: Path) -> None:
    """A ``claude`` on PATH with no ~/.claude still gets the one-click repair.

    ``detect_installed_agents()`` keys on ~/.claude, so gating on it alone hides
    the nudge from the exact users who see the startup recommendation (because
    ``_is_claude_code_present`` adds a .claude/skills target they do not have).
    """
    assert (
        _evaluate_nudge(
            tmp_path,
            agents=(),
            claude_on_path=True,
            installed_skills=("app:agents:developing-with-streamlit",),
            completeness="partial",
        )
        is True
    )


def test_should_show_skills_nudge_hidden_when_skills_installed(tmp_path: Path) -> None:
    """No nudge when the bundled skills are already installed.

    ``completeness`` is passed explicitly: the helper defaults to ``absent`` so
    its default world is coherent (nothing installed anywhere), which would make
    this the foreign-harness branch rather than the finished install it describes.
    """
    assert (
        _evaluate_nudge(
            tmp_path,
            installed_skills=("home:claude:developing-with-streamlit",),
            completeness="complete",
        )
        is False
    )


def test_should_show_skills_nudge_when_install_is_partial(tmp_path: Path) -> None:
    """A marker in .agents with nothing in .claude still shows the nudge.

    A detected SKILL.md is not proof the agent can load it. The nudge's
    one-click install fills the missing target.
    """
    assert (
        _evaluate_nudge(
            tmp_path,
            installed_skills=("app:agents:developing-with-streamlit",),
            completeness="partial",
        )
        is True
    )


def test_nudge_is_not_suppressed_by_a_real_partial_tree(tmp_path: Path) -> None:
    """End-to-end: a real .agents-only tree still triggers the nudge.

    Unlike the mocked test above, this runs the real ``_install_completeness``
    against real directories, so a change that re-gates on
    ``detect_installed_skills`` alone would fail here. Only the target dirs are
    real - the rest is stubbed, or the gate would read the developer's own home.
    """
    agents_dir = tmp_path / "project" / ".agents" / "skills"
    claude_dir = tmp_path / "project" / ".claude" / "skills"
    skill_dir = agents_dir / skills._GLOBAL_SKILL_NAME
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("# Skill\n", encoding="utf-8")

    options = {"server.headless": False, "logger.hideWelcomeMessage": False}

    with (
        patch("streamlit.config.get_option", side_effect=options.__getitem__),
        patch.object(
            skills,
            "_nudge_dismissed_marker_path",
            return_value=tmp_path / ".skills_nudge_dismissed",
        ),
        patch.object(skills, "detect_installed_agents", return_value=["claude"]),
        patch.object(
            skills,
            "detect_installed_skills",
            return_value=["app:agents:developing-with-streamlit"],
        ),
        patch.object(skills, "_find_project_root", return_value=tmp_path / "project"),
        patch.object(
            skills, "_get_project_target_dirs", return_value=[agents_dir, claude_dir]
        ),
        patch.object(skills, "_get_global_target_dirs", return_value=[]),
        patch.object(skills, "_one_click_install_would_be_refused", return_value=False),
    ):
        assert skills.nudge_suppression_reason() == ""


@_needs_permission_bits
def test_nudge_is_hidden_when_no_install_target_can_be_read(tmp_path: Path) -> None:
    """End-to-end: an unreadable install tree does not trigger the nudge.

    The skill is installed but every target dir raises, so
    ``detect_installed_skills`` and ``_install_completeness`` both see nothing.
    Without the ``unknown`` state they would agree on "not installed" and nudge a
    correctly-installed user on every rerun.
    """
    agents_dir = tmp_path / "project" / ".agents" / "skills"
    (agents_dir / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

    options = {"server.headless": False, "logger.hideWelcomeMessage": False}

    with (
        patch("streamlit.config.get_option", side_effect=options.__getitem__),
        patch.object(
            skills,
            "_nudge_dismissed_marker_path",
            return_value=tmp_path / ".skills_nudge_dismissed",
        ),
        patch.object(skills, "detect_installed_agents", return_value=["claude"]),
        # Empty for the same reason the dirs are unreadable: the marker scan
        # cannot see into them either.
        patch.object(skills, "detect_installed_skills", return_value=[]),
        patch.object(skills, "_find_project_root", return_value=tmp_path / "project"),
        patch.object(skills, "_get_project_target_dirs", return_value=[agents_dir]),
        patch.object(skills, "_get_global_target_dirs", return_value=[]),
        patch.object(skills, "_one_click_install_would_be_refused", return_value=False),
        _unreadable(agents_dir),
    ):
        assert skills.nudge_suppression_reason() == "check_unreadable"


def test_should_show_skills_nudge_hidden_when_marker_is_from_another_harness(
    tmp_path: Path,
) -> None:
    """A marker outside our target dirs still counts as installed.

    Someone who put the skill in .cursor/skills by hand has a working setup that
    ``streamlit skills`` did not create; ``absent`` there means "we never wrote
    here", not "the user is missing the skill", so nudging them is just noise.
    """
    assert (
        _evaluate_nudge(
            tmp_path,
            installed_skills=("app:cursor:developing-with-streamlit",),
            completeness="absent",
        )
        is False
    )


def test_should_show_skills_nudge_hidden_when_install_would_conflict(
    tmp_path: Path,
) -> None:
    """No nudge when a one-click install would deterministically refuse (a
    non-managed file/dir occupies every target). Without this the user is stuck
    in a nudge -> install -> conflict loop with no reachable SKILL.md to break
    it."""
    assert _evaluate_nudge(tmp_path, would_be_refused=True) is False


def test_should_show_skills_nudge_returns_false_on_error() -> None:
    """A detection failure suppresses the nudge rather than raising."""
    with patch("streamlit.config.get_option", side_effect=RuntimeError("boom")):
        assert skills.should_show_skills_nudge() is False


def test_nudge_suppression_reason_is_check_failed_on_error() -> None:
    """A detection failure reports ``check_failed``, not just a falsy answer.

    The boolean wrapper above cannot tell ``check_failed`` from any other
    suppression reason, and the reason is what reaches telemetry.
    """
    with patch("streamlit.config.get_option", side_effect=RuntimeError("boom")):
        assert skills.nudge_suppression_reason() == "check_failed"


def test_write_nudge_dismissed_marker_creates_file(tmp_path: Path) -> None:
    """Writing the marker creates the file (and any missing parent dirs)."""
    marker = tmp_path / ".streamlit" / ".skills_nudge_dismissed"
    with patch.object(skills, "_nudge_dismissed_marker_path", return_value=marker):
        skills.write_nudge_dismissed_marker()
        # A second call must not raise even though the marker already exists.
        skills.write_nudge_dismissed_marker()

    assert marker.is_file()


def test_nudge_dismissed_marker_path_under_streamlit_dir() -> None:
    """The marker lives under the user's ``.streamlit`` config directory."""
    path = skills._nudge_dismissed_marker_path()
    assert path.name == ".skills_nudge_dismissed"
    assert path.parent.name == ".streamlit"


class TestSummarizeInstall:
    """Tests for summarize_install (the user-facing in-app nudge summary)."""

    def test_reports_distinct_install_locations(self) -> None:
        """Newly installed skills are summarized by their parent directories."""
        result = skills._InstallResult(
            installed=[
                ".agents/skills/developing-with-streamlit",
                ".claude/skills/developing-with-streamlit",
            ]
        )
        assert (
            skills.summarize_install(result)
            == "Installed to .agents/skills, .claude/skills."
        )

    def test_deduplicates_and_sorts_locations(self) -> None:
        """Multiple skills under one directory collapse to a single location."""
        result = skills._InstallResult(
            installed=[
                ".claude/skills/b",
                ".agents/skills/a",
                ".agents/skills/b",
            ]
        )
        assert (
            skills.summarize_install(result)
            == "Installed to .agents/skills, .claude/skills."
        )

    def test_reports_already_up_to_date(self) -> None:
        """When nothing new was installed, report the up-to-date state."""
        result = skills._InstallResult(up_to_date=[".agents/skills/foo"])
        assert skills.summarize_install(result) == "Skills are already up to date."

    def test_installed_takes_precedence_over_up_to_date(self) -> None:
        """A mixed result leads with what was newly installed, not up-to-date."""
        result = skills._InstallResult(
            installed=[".agents/skills/foo"], up_to_date=[".claude/skills/foo"]
        )
        assert skills.summarize_install(result) == "Installed to .agents/skills."

    def test_empty_result_has_no_summary(self) -> None:
        """An empty result yields no summary text (nothing to report)."""
        assert skills.summarize_install(skills._InstallResult()) == ""

    def test_collapses_absolute_paths_to_harness_skills(self) -> None:
        """When install paths are absolute (app run from a subdirectory), the
        summary still collapses to the concise ``<harness>/skills`` label.
        """
        result = skills._InstallResult(
            installed=[
                "/home/user/repo/.agents/skills/developing-with-streamlit",
                "/home/user/repo/.claude/skills/developing-with-streamlit",
            ]
        )
        assert (
            skills.summarize_install(result)
            == "Installed to .agents/skills, .claude/skills."
        )

    def test_global_install_keeps_tilde_prefix(self) -> None:
        """A global (home) install keeps its ``~`` so it isn't mislabeled as
        project-local. (Global fallback display paths are home-relative.)
        """
        result = skills._InstallResult(
            installed=["~/.agents/skills/developing-with-streamlit"]
        )
        assert skills.summarize_install(result) == "Installed to ~/.agents/skills."

    def test_reports_skipped_alongside_installed(self) -> None:
        """A partial install (some installed, some skipped) is not presented as
        a clean success: the skipped skills are surfaced too.
        """
        result = skills._InstallResult(
            installed=[".agents/skills/foo"],
            skipped=[".claude/skills/foo (existing file or directory)"],
        )
        assert skills.summarize_install(result) == (
            "Installed to .agents/skills. 1 skill skipped due to conflicts."
        )

    def test_reports_skipped_alongside_up_to_date(self) -> None:
        """Skipped skills are surfaced even when nothing new was installed, so an
        up-to-date result with conflicts isn't mistaken for fully installed.
        """
        result = skills._InstallResult(
            up_to_date=[".agents/skills/foo"],
            skipped=[
                ".claude/skills/foo (existing symlink)",
                ".agents/skills/bar (existing file)",
            ],
        )
        assert skills.summarize_install(result) == (
            "Skills are already up to date. 2 skills skipped due to conflicts."
        )


class TestConflictError:
    """_conflict_error names the specific conflicting paths (the message the
    in-app nudge shows verbatim), collapsed so it never leaks an absolute path.
    """

    def test_names_paths_collapsed_to_harness_tail(self) -> None:
        """Absolute target paths collapse to the concise <harness>/skills/<skill>
        tail, and multiple conflicts read as a plural list."""
        err = skills._conflict_error(
            [
                (
                    "/abs/tmp/proj/.agents/skills/developing-with-streamlit "
                    "(existing file or directory)"
                ),
                (
                    "/abs/tmp/proj/.claude/skills/developing-with-streamlit "
                    "(existing file or directory)"
                ),
            ]
        )
        message = err.format_message()
        assert "/abs/tmp/proj" not in message
        assert ".agents/skills/developing-with-streamlit" in message
        assert ".claude/skills/developing-with-streamlit" in message
        assert "already exist." in message
        assert "Remove them and try again." in message

    def test_path_containing_a_parenthetical_still_collapses(self) -> None:
        """A directory name containing " (" must not truncate the collapse.

        The reason is appended as the last parenthetical, so the split has to come
        from the right. Splitting from the left cuts the path at the directory's
        own " (", leaving too few components for the last-three-parts collapse —
        which then emits the leading directories verbatim, i.e. the user's home
        path and username.
        """
        err = skills._conflict_error(
            [
                (
                    "/Users/alice/My App (old)/.claude/skills/"
                    "developing-with-streamlit (existing file or directory)"
                )
            ]
        )
        message = err.format_message()
        assert "/Users/alice" not in message
        assert "alice" not in message
        assert ".claude/skills/developing-with-streamlit already exists." in message

    def test_single_conflict_reads_singular(self) -> None:
        """A lone conflict uses singular phrasing ("exists" / "it")."""
        err = skills._conflict_error(
            [".agents/skills/developing-with-streamlit (existing symlink)"]
        )
        message = err.format_message()
        assert ".agents/skills/developing-with-streamlit already exists." in message
        assert "Remove it and try again." in message

    def test_conflict_error_carries_conflict_reason(self) -> None:
        """The conflict error is an ``InstallError`` tagged ``reason="conflict"`` so
        the handler forwards it to install-failure telemetry."""
        err = skills._conflict_error(
            [".agents/skills/developing-with-streamlit (existing file or directory)"]
        )
        assert isinstance(err, skills.InstallError)
        assert err.reason == "conflict"


class TestInstallSkillsReturnsResult:
    """install_skills returns the structured result for callers (e.g. the nudge)."""

    def test_project_install_returns_installed_paths(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """A project-mode install returns the newly created skill paths."""
        _skip_if_symlinks_not_supported(tmp_path)
        project_dir = tmp_path / "project"
        project_dir.mkdir()

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = skills.install_skills(yes=True)

        assert any("developing-with-streamlit" in path for path in result.installed)
        # A fresh install into an empty project skips nothing.
        assert result.skipped == []


class TestInstallOutputCannotFailInstall:
    """Printing install output never fails the install it describes."""

    def test_unencodable_glyph_is_replaced_and_encodable_text_is_kept(self) -> None:
        """A glyph the stream cannot encode is replaced; text it can encode is kept."""
        # € is in cp1252 but not in Latin-1, the "charmap" codec the error reports.
        with _cp1252_stdout() as stdout:
            skills._safe_echo("✓ C:\\Users\\José\\€ budget", fg="green")

        assert stdout.getvalue().decode("cp1252") == "? C:\\Users\\José\\€ budget\n"

    def test_project_install_completes_on_a_cp1252_stdout(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """The install lays the symlinks and reports them as installed."""
        _skip_if_symlinks_not_supported(tmp_path)
        project_dir = tmp_path / "project"
        project_dir.mkdir()

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
            _cp1252_stdout() as stdout,
        ):
            result = skills.install_skills(yes=True)

        assert result.installed
        assert (
            project_dir / ".agents" / "skills" / "developing-with-streamlit"
        ).is_symlink()
        assert "? Installed:" in stdout.getvalue().decode("cp1252")

    def test_global_fallback_completes_on_a_cp1252_stdout(
        self, tmp_path: Path, mock_source_skills_dir: Path, mock_meta_skill_dir: Path
    ) -> None:
        """The "symlinks not supported" warning does not stop the fallback copy."""
        project_dir = tmp_path / "project"
        project_dir.mkdir()
        home = tmp_path / "home"

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
            patch.object(
                skills, "_symlink_blocker", return_value="symlinks_no_privilege"
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=home),
            _cp1252_stdout() as stdout,
        ):
            result = skills.install_skills(yes=True)

        assert result.fallback_reason == "symlinks_no_privilege"
        assert (
            home / ".agents" / "skills" / "developing-with-streamlit" / "SKILL.md"
        ).is_file()
        assert "? Symlinks not supported" in stdout.getvalue().decode("cp1252")

    @pytest.mark.parametrize(
        "error",
        [BrokenPipeError(errno.EPIPE, "Broken pipe"), NoSessionContext()],
        ids=["launcher_exited", "stdout_redirected_into_an_element"],
    )
    def test_install_completes_when_stdout_raises(
        self, tmp_path: Path, mock_meta_skill_dir: Path, error: Exception
    ) -> None:
        """The install succeeds even when every write to stdout raises."""
        home = tmp_path / "home"

        with (
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
            patch("pathlib.Path.home", return_value=home),
            patch("click.echo", side_effect=error),
        ):
            result = skills.install_skills(global_mode=True, yes=True)

        assert result.installed
        assert (
            home / ".agents" / "skills" / "developing-with-streamlit" / "SKILL.md"
        ).is_file()


class TestInstallDetectRoundtrip:
    """A successful one-click install must land where the nudge's skill
    detection scans, so ``should_show_skills_nudge`` returns ``False``
    afterwards and the nudge stops re-appearing — even when the install root is
    neither the app dir nor the git root.

    This is the regression guard for the install/detection project-root
    divergence. Detection now resolves its project root via the very same
    ``skills._find_project_root`` the installer uses, so the two cannot drift;
    this end-to-end test confirms the install->detect roundtrip closes. The
    pre-existing tests only covered the standard ``.git``-at-the-root layout,
    which masked the original bug.
    """

    @pytest.mark.parametrize("with_git", [True, False])
    def test_detection_sees_install_in_agent_config_ancestor(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_git: bool
    ) -> None:
        """Install lands in a ``.claude`` ancestor between the app dir and the
        (optional) git root; detection must still find it. ``with_git=True`` is
        the monorepo/per-package case; ``with_git=False`` is the no-git case.
        """

        _skip_if_symlinks_not_supported(tmp_path)

        # ``resolve()`` the base so the relative install symlink never dangles
        # through a symlinked ancestor (e.g. macOS /var -> /private/var).
        base = tmp_path.resolve()

        # Isolated HOME: an agent harness present, but no skills installed there.
        home = base / "home"
        (home / ".claude").mkdir(parents=True)
        monkeypatch.setenv("HOME", str(home))

        # Bundled source skill the installer symlinks to.
        source_dir = base / "pkg" / ".agents" / "skills"
        skill_dir = source_dir / "developing-with-streamlit"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("# Skill\n", encoding="utf-8")

        # Layout: per-package ``.claude`` one level in, app nested below it. The
        # install root (the package) is neither the app dir nor the git root.
        repo = base / "repo"
        repo.mkdir()
        if with_git:
            (repo / ".git").mkdir()
        package = repo / "package"
        (package / ".claude").mkdir(parents=True)
        app_dir = package / "src"
        app_dir.mkdir()

        def clear_caches() -> None:
            skills._detect_installed_skills_cached.cache_clear()
            skills._detect_installed_agents_cached.cache_clear()

        with (
            patch.object(skills, "_get_source_skills_dir", return_value=source_dir),
            # Not headless / welcome message not hidden, so only detection gates.
            patch("streamlit.config.get_option", return_value=False),
            # ~/.claude above says Claude Code is present; pin it so the
            # .claude target does not depend on the machine's PATH.
            patch.object(skills, "_is_claude_code_present", return_value=True),
        ):
            clear_caches()
            # Pre-install the nudge is recommended (agent present, no skills).
            assert skills.should_show_skills_nudge(str(app_dir)) is True

            skills.install_skills(global_mode=False, yes=True, app_dir=str(app_dir))

            # Mimic the in-app handler invalidating the detection cache.
            skills.clear_installed_skills_cache()
            clear_caches()

            # The install landed in the package's agent-config dirs...
            assert (
                package / ".claude" / "skills" / "developing-with-streamlit"
            ).exists()
            # ...and detection now sees it, so the nudge is suppressed. Without
            # the project-root unification, both of these would be the
            # pre-install values (empty / True) and the nudge would re-appear.
            assert skills.detect_installed_skills(str(app_dir)) != []
            assert skills.should_show_skills_nudge(str(app_dir)) is False


class TestSymlinkTargetWouldConflict:
    """_symlink_target_would_conflict is the shared per-target conflict rule: a
    real (non-symlink) file or directory blocks; a symlink or a missing path
    does not."""

    def test_real_file_conflicts(self, tmp_path: Path) -> None:
        """A regular file at the target blocks a symlink install."""
        target = tmp_path / "developing-with-streamlit"
        target.write_text("not a skill", encoding="utf-8")
        assert skills._symlink_target_would_conflict(target) is True

    def test_real_directory_conflicts(self, tmp_path: Path) -> None:
        """A real directory at the target blocks a symlink install."""
        target = tmp_path / "developing-with-streamlit"
        target.mkdir()
        assert skills._symlink_target_would_conflict(target) is True

    def test_valid_symlink_does_not_conflict(self, tmp_path: Path) -> None:
        """A symlink is replaced by the installer, not blocked."""
        _skip_if_symlinks_not_supported(tmp_path)
        real = tmp_path / "real"
        real.mkdir()
        link = tmp_path / "developing-with-streamlit"
        link.symlink_to(real, target_is_directory=True)
        assert skills._symlink_target_would_conflict(link) is False

    def test_broken_symlink_does_not_conflict(self, tmp_path: Path) -> None:
        """A broken symlink (exists() is False) is not a conflict; the installer
        unlinks and replaces it."""
        _skip_if_symlinks_not_supported(tmp_path)
        link = tmp_path / "developing-with-streamlit"
        link.symlink_to(tmp_path / "missing", target_is_directory=True)
        assert skills._symlink_target_would_conflict(link) is False

    def test_missing_path_does_not_conflict(self, tmp_path: Path) -> None:
        """An absent target is free for the installer to create."""
        target = tmp_path / "developing-with-streamlit"
        assert skills._symlink_target_would_conflict(target) is False


class TestCopyTargetWouldConflict:
    """_copy_target_would_conflict is the shared per-target conflict rule for the
    global (copy) install, and is narrower than its symlink counterpart: only a
    real file blocks, because the copy replaces a real directory."""

    def test_real_file_conflicts(self, tmp_path: Path) -> None:
        """A regular file at the target blocks a copy install."""
        target = tmp_path / "developing-with-streamlit"
        target.write_text("not a skill", encoding="utf-8")
        assert skills._copy_target_would_conflict(target) is True

    def test_real_directory_does_not_conflict(self, tmp_path: Path) -> None:
        """The copy stages to a temp dir and swaps, so a real directory is
        replaced rather than blocked - the one case where the copy rule must
        diverge from the symlink rule."""
        target = tmp_path / "developing-with-streamlit"
        target.mkdir()
        assert skills._copy_target_would_conflict(target) is False
        # Guard the divergence itself: symlink mode DOES treat this as a conflict.
        assert skills._symlink_target_would_conflict(target) is True

    def test_symlink_does_not_conflict(self, tmp_path: Path) -> None:
        """A name-owned symlink is unlinked and replaced, not blocked."""
        _skip_if_symlinks_not_supported(tmp_path)
        real = tmp_path / "real"
        real.write_text("x", encoding="utf-8")
        link = tmp_path / "developing-with-streamlit"
        link.symlink_to(real)
        assert skills._copy_target_would_conflict(link) is False

    def test_missing_path_does_not_conflict(self, tmp_path: Path) -> None:
        """An absent target is free for the copy to create."""
        assert (
            skills._copy_target_would_conflict(tmp_path / "developing-with-streamlit")
            is False
        )

    def test_matches_install_skill_copy_skip_decision(self, tmp_path: Path) -> None:
        """Ties the rule to the installer it gates: a file the rule calls a
        conflict is exactly what _install_skill_copy skips, and a directory it
        clears is one _install_skill_copy actually replaces."""
        source_dir = tmp_path / "src"
        (source_dir / "developing-with-streamlit").mkdir(parents=True)
        (source_dir / "developing-with-streamlit" / "SKILL.md").write_text(
            "# Skill\n", encoding="utf-8"
        )

        blocked_dir = tmp_path / "blocked"
        blocked_dir.mkdir()
        (blocked_dir / "developing-with-streamlit").write_text("x", encoding="utf-8")
        blocked_result = skills._InstallResult()
        skills._install_skill_copy(
            "developing-with-streamlit",
            source_dir,
            blocked_dir,
            blocked_result,
            {"developing-with-streamlit"},
        )
        assert any("existing file" in s for s in blocked_result.skipped)
        assert not blocked_result.installed

        free_dir = tmp_path / "free"
        (free_dir / "developing-with-streamlit").mkdir(parents=True)
        free_result = skills._InstallResult()
        skills._install_skill_copy(
            "developing-with-streamlit",
            source_dir,
            free_dir,
            free_result,
            {"developing-with-streamlit"},
        )
        assert free_result.installed
        assert not free_result.skipped


class TestOneClickInstallWouldBeRefused:
    """_one_click_install_would_be_refused mirrors the installer mode-aware: it
    returns True only when the mode the installer would actually use is fully
    blocked — every project symlink target by a real file/dir, or, when symlinks
    are unsupported, every global copy target by a real file. It reuses the
    installer's own resolvers so the display gate cannot drift from the install."""

    @staticmethod
    def _run(
        *,
        source_dir: Path,
        target_dirs: list[Path],
        global_target_dirs: list[Path] | None = None,
        symlinks_supported: bool = True,
        project_root: Path | None = None,
    ) -> bool:
        with (
            patch.object(skills, "_get_source_skills_dir", return_value=source_dir),
            patch.object(
                skills, "_find_project_root", return_value=project_root or source_dir
            ),
            patch.object(skills, "_get_project_target_dirs", return_value=target_dirs),
            patch.object(
                skills, "_get_global_target_dirs", return_value=global_target_dirs or []
            ),
            patch.object(
                skills,
                "_symlink_blocker",
                return_value=None if symlinks_supported else "symlinks_unsupported",
            ),
        ):
            return skills._one_click_install_would_be_refused(None)

    def test_file_at_sole_target_is_refused(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """A regular file occupying the only target -> deterministic refusal."""
        target_dir = tmp_path / ".agents" / "skills"
        target_dir.mkdir(parents=True)
        (target_dir / "developing-with-streamlit").write_text("x", encoding="utf-8")
        assert self._run(source_dir=mock_source_skills_dir, target_dirs=[target_dir])

    def test_empty_dir_at_target_is_refused(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """A real (empty) directory at the target is a conflict in symlink mode."""
        target_dir = tmp_path / ".agents" / "skills"
        (target_dir / "developing-with-streamlit").mkdir(parents=True)
        assert self._run(source_dir=mock_source_skills_dir, target_dirs=[target_dir])

    def test_all_targets_blocked_is_refused(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Refusal requires every target blocked (project + .claude)."""
        agents_dir = tmp_path / ".agents" / "skills"
        claude_dir = tmp_path / ".claude" / "skills"
        for d in (agents_dir, claude_dir):
            (d / "developing-with-streamlit").mkdir(parents=True)
        assert self._run(
            source_dir=mock_source_skills_dir, target_dirs=[agents_dir, claude_dir]
        )

    def test_one_free_target_is_not_refused(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """A single installable target means partial success, not a refusal, so
        the nudge must keep showing."""
        agents_dir = tmp_path / ".agents" / "skills"
        claude_dir = tmp_path / ".claude" / "skills"
        (agents_dir / "developing-with-streamlit").mkdir(parents=True)
        claude_dir.mkdir(parents=True)  # free
        assert not self._run(
            source_dir=mock_source_skills_dir, target_dirs=[agents_dir, claude_dir]
        )

    def test_symlink_at_target_is_not_refused(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """A symlink is replaced, not blocked -> not a refusal."""
        _skip_if_symlinks_not_supported(tmp_path)
        target_dir = tmp_path / ".agents" / "skills"
        target_dir.mkdir(parents=True)
        (target_dir / "developing-with-streamlit").symlink_to(
            mock_source_skills_dir / "developing-with-streamlit",
            target_is_directory=True,
        )
        assert not self._run(
            source_dir=mock_source_skills_dir, target_dirs=[target_dir]
        )

    def test_missing_target_skill_is_not_refused(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """An absent target skill path is installable -> not a refusal."""
        target_dir = tmp_path / ".agents" / "skills"
        target_dir.mkdir(parents=True)  # the skill subpath is absent
        assert not self._run(
            source_dir=mock_source_skills_dir, target_dirs=[target_dir]
        )

    def test_no_bundled_skills_is_not_refused(self, tmp_path: Path) -> None:
        """With no discoverable bundled skills there is nothing to refuse."""
        empty_source = tmp_path / ".agents" / "skills"
        empty_source.mkdir(parents=True)
        target_dir = tmp_path / "t"
        (target_dir / "developing-with-streamlit").mkdir(parents=True)
        assert not self._run(source_dir=empty_source, target_dirs=[target_dir])

    def test_symlinks_unsupported_free_global_is_not_refused(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Symlinks unsupported + a blocked project target but a free global
        target: the install falls back to a global copy that succeeds, so the
        nudge must keep showing."""
        project_target = tmp_path / ".agents" / "skills"
        (project_target / "developing-with-streamlit").mkdir(parents=True)
        global_target = tmp_path / "home" / ".agents" / "skills"
        global_target.mkdir(parents=True)  # free - no blocker
        assert not self._run(
            source_dir=mock_source_skills_dir,
            target_dirs=[project_target],
            global_target_dirs=[global_target],
            symlinks_supported=False,
        )

    def test_copy_mode_all_global_files_blocked_is_refused(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Symlinks unsupported + a real FILE at every global target: the global
        copy fallback deterministically refuses, so suppress the nudge (the
        Windows-without-Developer-Mode residual loop this closes)."""
        g_agents = tmp_path / "home" / ".agents" / "skills"
        g_claude = tmp_path / "home" / ".claude" / "skills"
        for g in (g_agents, g_claude):
            g.mkdir(parents=True)
            (g / "developing-with-streamlit").write_text("x", encoding="utf-8")
        assert self._run(
            source_dir=mock_source_skills_dir,
            target_dirs=[tmp_path / ".agents" / "skills"],  # project targets free
            global_target_dirs=[g_agents, g_claude],
            symlinks_supported=False,
        )

    def test_copy_mode_ignores_free_project_targets(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Regression guard: in copy mode the install ignores project targets, so
        a blocked global target refuses even when project targets are free -
        the exact case a project-only check would miss."""
        project_target = tmp_path / ".agents" / "skills"
        project_target.mkdir(parents=True)  # free
        g = tmp_path / "home" / ".agents" / "skills"
        g.mkdir(parents=True)
        (g / "developing-with-streamlit").write_text("x", encoding="utf-8")
        assert self._run(
            source_dir=mock_source_skills_dir,
            target_dirs=[project_target],
            global_target_dirs=[g],
            symlinks_supported=False,
        )

    def test_copy_mode_real_dir_at_global_is_not_refused(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """A real DIRECTORY at a global target is replaced by the copy (not a
        conflict), so it is not a refusal - unlike the symlink-mode rule."""
        g = tmp_path / "home" / ".agents" / "skills"
        (g / "developing-with-streamlit").mkdir(parents=True)
        assert not self._run(
            source_dir=mock_source_skills_dir,
            target_dirs=[tmp_path / ".agents" / "skills"],
            global_target_dirs=[g],
            symlinks_supported=False,
        )

    def test_resolver_error_fails_open(self) -> None:
        """A probe error suppresses nothing: returns False so the nudge still
        shows rather than being spuriously hidden."""
        with patch.object(
            skills, "_get_source_skills_dir", side_effect=OSError("boom")
        ):
            assert skills._one_click_install_would_be_refused(None) is False


class TestNudgeSuppressedWhenInstallWouldConflict:
    """End-to-end: when a non-managed file/dir occupies every install target the
    marker-based detection can't see it (no SKILL.md), but the installer refuses
    with a conflict error. The display gate must suppress the nudge so the user is
    not stuck in an unbreakable nudge -> install -> conflict loop. Ties the gate's
    suppression to the installer's refusal on identical filesystem state.
    """

    @staticmethod
    def _clear_caches() -> None:
        skills._detect_installed_skills_cached.cache_clear()
        skills._detect_installed_agents_cached.cache_clear()

    @staticmethod
    def _bundled_source(base: Path) -> Path:
        source_dir = base / "pkg" / ".agents" / "skills"
        skill_dir = source_dir / "developing-with-streamlit"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
        return source_dir

    @pytest.mark.parametrize("blocker", ["file", "dir"])
    def test_gate_suppresses_exactly_what_install_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, blocker: str
    ) -> None:
        """A blocking file/dir at EVERY target: detection empty, gate False,
        install raises a conflict."""
        _skip_if_symlinks_not_supported(tmp_path)
        base = tmp_path.resolve()

        home = base / "home"
        (home / ".claude").mkdir(parents=True)
        monkeypatch.setenv("HOME", str(home))

        source_dir = self._bundled_source(base)

        project = base / "project"
        app_dir = project / "src"
        app_dir.mkdir(parents=True)

        # Occupy every project target with a non-managed blocker (no SKILL.md).
        for target in (
            project / ".agents" / "skills",
            project / ".claude" / "skills",
        ):
            target.mkdir(parents=True)
            blocking = target / "developing-with-streamlit"
            if blocker == "file":
                blocking.write_text("not a skill", encoding="utf-8")
            else:
                blocking.mkdir()

        with (
            patch.object(skills, "_get_source_skills_dir", return_value=source_dir),
            patch("streamlit.config.get_option", return_value=False),
        ):
            self._clear_caches()
            # No reachable SKILL.md -> marker detection sees nothing...
            assert skills.detect_installed_skills(str(app_dir)) == []
            # ...but the gate suppresses because the install can only conflict.
            assert skills.should_show_skills_nudge(str(app_dir)) is False
            # ...and the install does deterministically refuse with a conflict.
            with pytest.raises(click.ClickException) as exc:
                skills.install_skills(global_mode=False, yes=True, app_dir=str(app_dir))
            assert "already exist" in str(exc.value)

    def test_partial_conflict_still_nudges(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Only one of two targets blocked: the install partially succeeds, so the
        gate must keep nudging rather than over-suppress."""
        _skip_if_symlinks_not_supported(tmp_path)
        base = tmp_path.resolve()

        home = base / "home"
        (home / ".claude").mkdir(parents=True)
        monkeypatch.setenv("HOME", str(home))

        source_dir = self._bundled_source(base)

        project = base / "project"
        app_dir = project / "src"
        app_dir.mkdir(parents=True)

        # Block only .agents/skills; leave .claude/skills free.
        blocked = project / ".agents" / "skills"
        blocked.mkdir(parents=True)
        (blocked / "developing-with-streamlit").write_text("x", encoding="utf-8")
        (project / ".claude" / "skills").mkdir(parents=True)

        with (
            patch.object(skills, "_get_source_skills_dir", return_value=source_dir),
            patch("streamlit.config.get_option", return_value=False),
            # ~/.claude above says Claude Code is present; pin it so the
            # .claude target does not depend on the machine's PATH.
            patch.object(skills, "_is_claude_code_present", return_value=True),
        ):
            self._clear_caches()
            assert skills.should_show_skills_nudge(str(app_dir)) is True
            # The install partially succeeds (does not raise): .claude gets it.
            result = skills.install_skills(
                global_mode=False, yes=True, app_dir=str(app_dir)
            )
            assert result.installed  # .claude/skills got the symlink
            assert result.skipped  # .agents/skills conflicted

    def test_copy_mode_loop_is_closed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Windows-without-Developer-Mode audience: symlinks unsupported, so the
        install falls back to a global COPY. When a real file occupies every
        global target the copy also refuses with a conflict error; the gate must
        suppress that loop too."""
        base = tmp_path.resolve()

        home = base / "home"
        (home / ".claude").mkdir(parents=True)
        monkeypatch.setenv("HOME", str(home))

        source_dir = self._bundled_source(base)

        project = base / "project"
        app_dir = project / "src"
        app_dir.mkdir(parents=True)

        # A real file blocks every global copy target (no SKILL.md).
        for g in (home / ".agents" / "skills", home / ".claude" / "skills"):
            g.mkdir(parents=True)
            (g / "developing-with-streamlit").write_text(
                "not a skill", encoding="utf-8"
            )

        with (
            patch.object(skills, "_get_source_skills_dir", return_value=source_dir),
            # Force the symlinks-unsupported path (both gate and install).
            patch.object(
                skills, "_symlink_blocker", return_value="symlinks_unsupported"
            ),
            patch("streamlit.config.get_option", return_value=False),
        ):
            self._clear_caches()
            assert skills.detect_installed_skills(str(app_dir)) == []
            assert skills.should_show_skills_nudge(str(app_dir)) is False
            with pytest.raises(click.ClickException) as exc:
                skills.install_skills(global_mode=False, yes=True, app_dir=str(app_dir))
            assert "already exist" in str(exc.value)


class TestNudgeGateSideEffects:
    """The display gate is re-evaluated on every script rerun, so its cost and its
    side effects on the user's project matter as much as its answer."""

    @staticmethod
    def _blocked_project(tmp_path: Path) -> tuple[Path, Path]:
        """Build the suppression scenario: a stray dir at every project target."""
        source_dir = tmp_path / "pkg" / ".agents" / "skills"
        (source_dir / "developing-with-streamlit").mkdir(parents=True)
        (source_dir / "developing-with-streamlit" / "SKILL.md").write_text(
            "# Skill\n", encoding="utf-8"
        )
        project = tmp_path / "project"
        for target in (project / ".agents" / "skills", project / ".claude" / "skills"):
            target.mkdir(parents=True)
            (target / "developing-with-streamlit").mkdir()
        return source_dir, project

    def test_symlink_probe_runs_once_across_reruns(self, tmp_path: Path) -> None:
        """_symlink_blocker writes a temp dir and symlink INTO project_root, so
        it must be cached: uncached, every rerun of a suppressed app would churn
        the user's project directory for a read-only eligibility check."""
        _skip_if_symlinks_not_supported(tmp_path)
        source_dir, project = self._blocked_project(tmp_path.resolve())

        with (
            patch.object(skills, "_get_source_skills_dir", return_value=source_dir),
            patch.object(skills, "_find_project_root", return_value=project),
            patch.object(
                skills,
                "_get_project_target_dirs",
                return_value=[
                    project / ".agents" / "skills",
                    project / ".claude" / "skills",
                ],
            ),
            patch.object(skills, "_get_global_target_dirs", return_value=[]),
            # Count the probe's actual write rather than trusting cache bookkeeping,
            # so a cache keyed on something volatile would still fail this.
            patch.object(
                skills.tempfile,
                "TemporaryDirectory",
                side_effect=tempfile.TemporaryDirectory,
            ) as mock_temp_dir,
        ):
            skills._symlink_blocker.cache_clear()
            for _ in range(3):
                assert skills._one_click_install_would_be_refused(None) is True

        assert mock_temp_dir.call_count == 1
        assert list(project.glob(".streamlit-skills-*")) == []

    def test_suppression_is_logged_once_naming_the_blockers(
        self, tmp_path: Path
    ) -> None:
        """Suppression is otherwise silent, leaving a developer no way to learn why
        the nudge never appears - so warn, naming the paths to remove, and only
        once per blocker set rather than on every rerun."""
        _skip_if_symlinks_not_supported(tmp_path)
        source_dir, project = self._blocked_project(tmp_path.resolve())
        target_dirs = [project / ".agents" / "skills", project / ".claude" / "skills"]

        with (
            patch.object(skills, "_get_source_skills_dir", return_value=source_dir),
            patch.object(skills, "_find_project_root", return_value=project),
            patch.object(skills, "_get_project_target_dirs", return_value=target_dirs),
            patch.object(skills, "_get_global_target_dirs", return_value=[]),
            patch.object(skills._LOGGER, "warning") as mock_warning,
        ):
            skills._log_nudge_suppressed_by_conflict.cache_clear()
            for _ in range(3):
                assert skills._one_click_install_would_be_refused(None) is True

        assert mock_warning.call_count == 1
        logged = mock_warning.call_args.args[-1]
        for target_dir in target_dirs:
            assert str(target_dir / "developing-with-streamlit") in logged

    def test_no_warning_when_the_install_can_proceed(self, tmp_path: Path) -> None:
        """The warning is tied to suppression: a free target means no suppression
        and so no console noise for the overwhelmingly common case."""
        _skip_if_symlinks_not_supported(tmp_path)
        source_dir, project = self._blocked_project(tmp_path.resolve())
        free_target = project / ".codex" / "skills"
        free_target.mkdir(parents=True)

        with (
            patch.object(skills, "_get_source_skills_dir", return_value=source_dir),
            patch.object(skills, "_find_project_root", return_value=project),
            patch.object(
                skills,
                "_get_project_target_dirs",
                return_value=[project / ".agents" / "skills", free_target],
            ),
            patch.object(skills, "_get_global_target_dirs", return_value=[]),
            patch.object(skills._LOGGER, "warning") as mock_warning,
        ):
            skills._log_nudge_suppressed_by_conflict.cache_clear()
            assert skills._one_click_install_would_be_refused(None) is False

        mock_warning.assert_not_called()


class TestGenerateGitignoreSnippetEdgeCases:
    """Edge cases for _generate_gitignore_snippet."""

    def test_target_dir_outside_project_root_uses_absolute_path(
        self, tmp_path: Path
    ) -> None:
        """Falls back to absolute path when target_dir is not relative to project_root."""
        project_root = tmp_path / "project"
        unrelated_dir = tmp_path / "elsewhere" / "skills"

        result = skills._generate_gitignore_snippet(
            ["my-skill"], [unrelated_dir], project_root
        )

        # Snippet should contain the absolute path of the unrelated dir
        assert f"{unrelated_dir}/my-skill" in result
        assert "my-skill/" not in result


class TestGetDisplayPath:
    """Tests for _get_display_path."""

    def test_returns_relative_path_when_under_base(self, tmp_path: Path) -> None:
        """Returns the path relative to base_path when nested."""
        target = tmp_path / "sub" / "file"
        result = skills._get_display_path(target, tmp_path)
        # Use as_posix-equivalent comparison to avoid OS-specific separator issues
        assert result.parts[-2:] == ("sub", "file")

    def test_returns_tilde_prefixed_path_when_under_home(self, tmp_path: Path) -> None:
        """Returns ~/<rel> when use_tilde=True and target is under base."""
        target = tmp_path / "sub" / "file"
        result = skills._get_display_path(target, tmp_path, use_tilde=True)
        assert result.parts[0] == "~"
        assert result.parts[-2:] == ("sub", "file")

    def test_returns_absolute_path_when_outside_base(self, tmp_path: Path) -> None:
        """Returns the original absolute target when not under base."""
        base = tmp_path / "base"
        target = tmp_path / "elsewhere" / "file"
        result = skills._get_display_path(target, base)
        assert result == target

    def test_returns_absolute_path_when_outside_base_with_tilde(
        self, tmp_path: Path
    ) -> None:
        """ValueError fallback returns the original path even when use_tilde=True."""
        base = tmp_path / "base"
        target = tmp_path / "elsewhere" / "file"
        result = skills._get_display_path(target, base, use_tilde=True)
        assert result == target


class TestAreSkillsInstalledErrorHandling:
    """Tests for OSError handling inside the directory-iteration loop."""

    def test_unreadable_target_does_not_mask_an_installed_one(
        self, tmp_path: Path
    ) -> None:
        """An unreadable target is unknown, not missing, so the scope stays complete.

        Reporting a correctly-installed user as partially installed because one
        target could not be read would print the startup recommendation on every
        run with nothing for them to fix.
        """
        first_dir = tmp_path / "first" / ".agents" / "skills"
        second_dir = tmp_path / "second" / ".claude" / "skills"
        (second_dir / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

        first_skill = first_dir / skills._GLOBAL_SKILL_NAME
        real_lstat = Path.lstat

        def patched_lstat(self: Path, **kwargs: Any) -> Any:
            if self == first_skill:
                raise OSError("Simulated filesystem failure")
            return real_lstat(self, **kwargs)

        with (
            patch.object(skills, "_find_project_root", return_value=tmp_path),
            patch.object(
                skills,
                "_get_project_target_dirs",
                return_value=[first_dir, second_dir],
            ),
            patch.object(skills, "_get_global_target_dirs", return_value=[]),
            patch("pathlib.Path.lstat", patched_lstat),
        ):
            assert skills.are_skills_installed() is True

    @_needs_permission_bits
    def test_install_we_cannot_inspect_does_not_print_the_recommendation(
        self, tmp_path: Path
    ) -> None:
        """Every target unreadable reports installed, so the tip stays quiet.

        The startup recommendation has no dismissal path, and the install it
        points at would hit the same permissions error, so printing it on every
        run of a possibly-fine setup is the worse error.
        """
        agents_dir = tmp_path / "home" / ".agents" / "skills"
        (agents_dir / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)

        with (
            patch.object(skills, "_find_project_root", side_effect=OSError),
            patch.object(skills, "_get_global_target_dirs", return_value=[agents_dir]),
            _unreadable(agents_dir),
        ):
            assert skills.are_skills_installed() is True


class TestSkillPresentIn:
    """Tests for _skill_present_in's three-way answer."""

    def test_missing_dir_is_absent(self, tmp_path: Path) -> None:
        """A target dir that does not exist reports the skill as absent."""
        assert skills._skill_present_in(tmp_path / "nope" / "skills") is False

    def test_parent_component_is_a_file_is_absent(self, tmp_path: Path) -> None:
        """A file where a target dir should be reports absent, not unknown."""
        not_a_dir = tmp_path / "skills"
        not_a_dir.write_text("", encoding="utf-8")
        assert skills._skill_present_in(not_a_dir) is False

    def test_dangling_symlink_counts_as_present(self, tmp_path: Path) -> None:
        """A broken symlink is still an install we should not overwrite silently.

        ``streamlit skills`` repairs these, so they must not read as absent -
        which is why the check uses ``lstat()`` rather than ``exists()``.
        """
        _skip_if_symlinks_not_supported(tmp_path)
        target_dir = tmp_path / "skills"
        target_dir.mkdir()
        (target_dir / skills._GLOBAL_SKILL_NAME).symlink_to(tmp_path / "gone")
        assert skills._skill_present_in(target_dir) is True

    @_needs_permission_bits
    def test_unreadable_dir_is_unknown(self, tmp_path: Path) -> None:
        """A dir we lack permission to stat into is unknown, not absent.

        ``exists()``/``is_symlink()`` swallow this error and answer False, which
        is why the check stats directly.
        """
        target_dir = tmp_path / "skills"
        (target_dir / skills._GLOBAL_SKILL_NAME).mkdir(parents=True)
        with _unreadable(target_dir):
            assert skills._skill_present_in(target_dir) is None


class TestConfirmProjectInstallationEdgeCases:
    """Edge cases for _confirm_project_installation."""

    def test_target_dir_outside_project_root_uses_absolute_path(
        self, tmp_path: Path
    ) -> None:
        """Shows absolute path when target_dir is not relative to project_root."""
        project_root = tmp_path / "project"
        unrelated_dir = tmp_path / "elsewhere" / "skills"

        with patch("click.confirm", return_value=True) as mock_confirm:
            result = skills._confirm_project_installation(
                project_root=project_root,
                skills=["my-skill"],
                target_dirs=[unrelated_dir],
            )

        assert result is True
        mock_confirm.assert_called_once()


class TestConfirmGlobalInstallationEdgeCases:
    """Edge cases for _confirm_global_installation."""

    def test_target_dir_outside_home_uses_absolute_path(self, tmp_path: Path) -> None:
        """Shows absolute path when target_dir is not relative to home."""
        home = tmp_path / "home"
        home.mkdir()
        unrelated_dir = tmp_path / "elsewhere" / "skills"

        with (
            patch("pathlib.Path.home", return_value=home),
            patch("click.confirm", return_value=True),
        ):
            result = skills._confirm_global_installation(target_dirs=[unrelated_dir])

        assert result is True


class TestInstallProjectSkillsNoFallback:
    """Tests for _install_project_skills with fallback_to_global=False."""

    @pytest.mark.parametrize(
        ("precheck_blocker", "install_skill_symlink_return"),
        [
            ("symlinks_unsupported", True),
            (None, False),
        ],
        ids=["symlinks_unsupported_globally", "individual_symlink_failed"],
    )
    def test_raises_symlinks_unsupported_without_fallback(
        self,
        tmp_path: Path,
        mock_source_skills_dir: Path,
        precheck_blocker: str | None,
        install_skill_symlink_return: bool,
    ) -> None:
        """Raises the symlinks_unsupported reason when fallback is disabled.

        Both no-fallback raise sites carry ``reason="symlinks_unsupported"``. Pin the
        reason, not just the parent ``ClickException``, so the telemetry vocabulary
        stays covered here the way it is everywhere else in this file.
        """
        project_dir = tmp_path / "project"
        project_dir.mkdir()

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch.object(skills, "_symlink_blocker", return_value=precheck_blocker),
            patch.object(
                skills,
                "_install_skill_symlink",
                return_value=install_skill_symlink_return,
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            with pytest.raises(
                skills.InstallError, match="Symlinks not supported"
            ) as exc:
                skills._install_project_skills(yes=True, fallback_to_global=False)

        assert exc.value.reason == "symlinks_unsupported"


class TestInstallProjectSkillsFallbackErrors:
    """Tests for fallback-to-global error handling in _install_project_skills."""

    @pytest.mark.parametrize(
        ("global_install_side_effect", "match"),
        [
            (click.exceptions.Abort(), "Installation incomplete"),
            (click.ClickException("global copy failure"), "global copy failure"),
        ],
        ids=["user_aborted_global_install", "global_install_click_exception"],
    )
    def test_fallback_to_global_surfaces_errors_as_clickexception(
        self,
        tmp_path: Path,
        mock_source_skills_dir: Path,
        global_install_side_effect: BaseException,
        match: str,
    ) -> None:
        """Errors from the global fallback install surface as a ClickException."""
        project_dir = tmp_path / "project"
        project_dir.mkdir()

        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch.object(skills, "_symlink_blocker", return_value=None),
            patch.object(skills, "_install_skill_symlink", return_value=False),
            patch.object(
                skills,
                "_install_global_skills",
                side_effect=global_install_side_effect,
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            with pytest.raises(click.ClickException, match=match):
                skills._install_project_skills(yes=True)


class TestInstallProjectSkillsFallbackSignal:
    """fallback_reason names WHY an install took the symlink->global path."""

    @pytest.mark.parametrize(
        ("precheck_blocker", "expected_reason"),
        [
            ("symlinks_no_privilege", "symlinks_no_privilege"),
            ("symlinks_denied", "symlinks_denied"),
            ("symlinks_unsupported", "symlinks_unsupported"),
            (None, "symlink_failed"),
        ],
        ids=["dev_mode_off", "project_dir_denied", "no_symlink_support", "link_failed"],
    )
    def test_fallback_records_its_cause(
        self,
        tmp_path: Path,
        mock_source_skills_dir: Path,
        precheck_blocker: str | None,
        expected_reason: str,
    ) -> None:
        """Each fallback route is recorded distinctly, not collapsed into one flag.

        A project install that can't lay symlinks is silently rerouted to a global
        copy, so it looks identical to a project install in the success telemetry.
        Most Windows users land here and then succeed, which makes this the label
        carrying their diagnostic signal — and Developer Mode being off is a
        documentable user action, while the others are not.
        """
        project_dir = tmp_path / "project"
        project_dir.mkdir()
        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch.object(skills, "_symlink_blocker", return_value=precheck_blocker),
            # Force the per-skill symlink to fail (only reached when the pre-check
            # said symlinks work); harmless on the pre-check path.
            patch.object(skills, "_install_skill_symlink", return_value=False),
            patch.object(
                skills,
                "_install_global_skills",
                return_value=skills._InstallResult(
                    installed=["~/.agents/skills/developing-with-streamlit"]
                ),
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = skills._install_project_skills(yes=True)

        assert result.fallback_reason == expected_reason

    def test_project_symlink_install_has_no_fallback_reason(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """A normal project (symlink) install records no fallback reason."""
        project_dir = tmp_path / "project"
        project_dir.mkdir()
        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch.object(skills, "_symlink_blocker", return_value=None),
            patch.object(skills, "_install_skill_symlink", return_value=True),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
        ):
            result = skills._install_project_skills(yes=True)

        assert result.fallback_reason is None


@pytest.mark.parametrize(
    "reason",
    sorted(
        {*get_args(skills._InstallFailureReason), *get_args(skills._FallbackReason)}
    ),
)
def test_every_reason_in_the_vocabulary_is_named_by_a_test(reason: str) -> None:
    """Fail when a reason is added to either vocabulary and no test names it.

    mypy constrains raise sites to the vocabulary but says nothing about the reverse
    direction: a value can be added, shipped, and never exercised, so nobody notices
    it is unreachable or mis-tagged until an analysis query returns an empty bucket.

    This is a tripwire on that gap, not proof the covering assertion is a good one -
    it only checks the literal appears somewhere in this file. The classes below are
    where it should appear.
    """
    source = Path(__file__).read_text(encoding="utf-8")
    assert f'"{reason}"' in source, (
        f"{reason!r} is in the reason vocabulary but no test in this file names it. "
        "Add one asserting the raise site or classification that produces it."
    )


class TestRaiseSiteReasons:
    """Every raise site reports the reason the telemetry vocabulary expects.

    mypy rejects an *invalid* reason but not a wrong *choice* among valid ones — so
    tagging the meta-skill check ``source_missing`` instead of ``source_incomplete``
    would type-check, ship, and quietly point a dashboard at the wrong packaging bug.
    The existing tests for these paths assert on user-facing messages, which a
    mis-tagged reason passes. These assert the reason itself.
    """

    def test_absent_skills_directory_is_source_missing(self, tmp_path: Path) -> None:
        """Nothing installed in the wheel at all -> missing package data."""
        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=tmp_path / "nope"
            ),
            pytest.raises(skills.InstallError) as exc,
        ):
            skills._install_project_skills(yes=True)

        assert exc.value.reason == "source_missing"

    def test_incomplete_meta_skill_is_source_incomplete(self, tmp_path: Path) -> None:
        """Directory present but a required file missing -> too-narrow glob.

        Distinct from source_missing on purpose: "the wheel has no skills" and "the
        wheel has the folder but not scripts/discover.py" are different packaging
        bugs with different fixes.
        """
        meta_dir = tmp_path / "meta"
        skill_dir = meta_dir / "developing-with-streamlit"
        skill_dir.mkdir(parents=True)
        # SKILL.md present, scripts/discover.py absent - the router without its target.
        (skill_dir / "SKILL.md").write_text("# Meta\n", encoding="utf-8")

        with (
            patch.object(skills, "_get_meta_skill_dir", return_value=meta_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
            pytest.raises(skills.InstallError) as exc,
        ):
            skills._install_global_skills(yes=True)

        assert exc.value.reason == "source_incomplete"

    def test_empty_skills_directory_is_no_skills(self, tmp_path: Path) -> None:
        """The directory exists but discovery found nothing installable."""
        empty = tmp_path / "empty"
        empty.mkdir()
        with (
            patch.object(skills, "_get_source_skills_dir", return_value=empty),
            pytest.raises(skills.InstallError) as exc,
        ):
            skills._install_project_skills(yes=True)

        assert exc.value.reason == "no_skills"

    def test_no_tty_without_yes_is_non_interactive(
        self, mock_source_skills_dir: Path
    ) -> None:
        """CLI-only: nothing to prompt on and --yes was not passed."""
        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch("sys.stdin.isatty", return_value=False),
            pytest.raises(skills.InstallError) as exc,
        ):
            skills.install_skills()

        assert exc.value.reason == "non_interactive"

    def test_cancelled_global_fallback_is_incomplete(
        self, tmp_path: Path, mock_source_skills_dir: Path
    ) -> None:
        """Project symlinks failed and the user declined the global fallback."""
        project_dir = tmp_path / "project"
        project_dir.mkdir()
        with (
            patch.object(
                skills, "_get_source_skills_dir", return_value=mock_source_skills_dir
            ),
            patch.object(skills, "_symlink_blocker", return_value=None),
            patch.object(skills, "_install_skill_symlink", return_value=False),
            patch.object(
                skills, "_install_global_skills", side_effect=click.exceptions.Abort()
            ),
            patch("pathlib.Path.cwd", return_value=project_dir),
            patch("pathlib.Path.home", return_value=tmp_path / "home"),
            pytest.raises(skills.InstallError) as exc,
        ):
            skills._install_project_skills(yes=True)

        assert exc.value.reason == "incomplete"


class TestSymlinkBlocker:
    """_symlink_blocker names WHY symlinks are unavailable, not just that they are."""

    def test_returns_none_when_symlinks_work(self, tmp_path: Path) -> None:
        """A successful probe reports no blocker."""
        _skip_if_symlinks_not_supported(tmp_path)
        source = tmp_path / "source"
        source.mkdir()
        assert skills._symlink_blocker(tmp_path, source) is None

    def test_identifies_windows_developer_mode_off(self, tmp_path: Path) -> None:
        """ERROR_PRIVILEGE_NOT_HELD is reported as symlinks_no_privilege.

        This is the single most useful value in the vocabulary: it means the account
        lacks SeCreateSymbolicLinkPrivilege, i.e. Developer Mode is off — the one
        cause of a global-fallback install that a user can simply fix. Collapsing it
        into "unsupported" would hide a documentable action behind a dead end.
        """
        source = tmp_path / "source"
        source.mkdir()
        denied = OSError(errno.EPERM, "A required privilege is not held")
        denied.winerror = 1314  # type: ignore[attr-defined]

        with patch.object(skills.Path, "symlink_to", side_effect=denied):
            assert skills._symlink_blocker(tmp_path, source) == "symlinks_no_privilege"

    def test_distinguishes_a_denied_project_directory(self, tmp_path: Path) -> None:
        """A plain permission denial is an environment problem, not a missing feature."""
        source = tmp_path / "source"
        source.mkdir()
        with patch.object(
            skills.Path, "symlink_to", side_effect=OSError(errno.EACCES, "denied")
        ):
            assert skills._symlink_blocker(tmp_path, source) == "symlinks_denied"

    def test_reports_unsupported_for_a_filesystem_without_symlinks(
        self, tmp_path: Path
    ) -> None:
        """NotImplementedError means the platform has no directory symlinks at all."""
        source = tmp_path / "source"
        source.mkdir()
        with patch.object(skills.Path, "symlink_to", side_effect=NotImplementedError):
            assert skills._symlink_blocker(tmp_path, source) == "symlinks_unsupported"

    def test_reports_unsupported_when_the_link_silently_is_not_one(
        self, tmp_path: Path
    ) -> None:
        """A probe that "succeeds" without producing a symlink is not support.

        Some filesystems accept the call and create something else. Claiming support
        we could not verify would route the install down the symlink path and fail
        later, with a worse reason attached.
        """
        source = tmp_path / "source"
        source.mkdir()
        with (
            patch.object(skills.Path, "symlink_to"),
            patch.object(skills.Path, "is_symlink", return_value=False),
        ):
            assert skills._symlink_blocker(tmp_path, source) == "symlinks_unsupported"

    def test_reports_unsupported_for_generic_oserror(self, tmp_path: Path) -> None:
        """Unclassified OSError from the probe is treated as unsupported."""
        source = tmp_path / "source"
        source.mkdir()
        with patch.object(
            skills.Path, "symlink_to", side_effect=OSError(errno.EIO, "io error")
        ):
            assert skills._symlink_blocker(tmp_path, source) == "symlinks_unsupported"


class TestFindGitRoot:
    """Tests for _find_git_root."""

    def test_returns_none_when_walk_budget_is_exhausted(self, tmp_path: Path) -> None:
        """A ``.git`` directory beyond the walk budget is treated as missing."""
        nested = tmp_path / "a" / "b" / "c"
        nested.mkdir(parents=True)
        (tmp_path / ".git").mkdir()
        with patch.object(skills, "_MAX_REPO_ROOT_WALK_DEPTH", 1):
            assert skills._find_git_root(str(nested)) is None


class TestClassifyWriteError:
    """classify_write_error maps OSError codes to actionable reasons."""

    @pytest.mark.parametrize(
        ("errno_name", "expected"),
        [
            ("EACCES", "write_denied"),
            ("EPERM", "write_denied"),
            ("EROFS", "write_denied"),
            ("ENOSPC", "write_no_space"),
            ("EBUSY", "write_locked"),
            ("ENAMETOOLONG", "write_name_too_long"),
        ],
    )
    def test_maps_posix_errnos(self, errno_name: str, expected: str) -> None:
        """Each POSIX code that implies a distinct fix gets its own reason."""
        code = getattr(errno, errno_name)
        assert skills.classify_write_error(OSError(code, "boom")) == expected

    def test_unrecognised_errno_stays_generic(self) -> None:
        """An unmapped code reports write_failed rather than being mis-bucketed.

        Guessing would be worse than admitting ignorance: a wrong specific reason
        sends whoever reads the telemetry after the wrong fix.
        """
        assert skills.classify_write_error(OSError(errno.EIO, "io")) == "write_failed"
        assert skills.classify_write_error(OSError()) == "write_failed"

    def test_winerror_takes_precedence_over_errno(self) -> None:
        """A Windows sharing violation is a lock, not a permissions problem.

        CPython maps ERROR_SHARING_VIOLATION (32) to EACCES, so trusting errno on
        Windows would report write_denied and point at folder ACLs — when the real
        cause is antivirus or a sync client holding the file, and the real fix is to
        retry. winerror is therefore consulted first.
        """
        locked = OSError(errno.EACCES, "in use")
        locked.winerror = 32  # type: ignore[attr-defined]
        assert skills.classify_write_error(locked) == "write_locked"

    def test_unrecognised_winerror_falls_back_to_errno(self) -> None:
        """An unmapped Windows code still uses whatever errno CPython supplied."""
        denied = OSError(errno.EACCES, "denied")
        denied.winerror = 1_000_000  # type: ignore[attr-defined]
        assert skills.classify_write_error(denied) == "write_denied"


class TestGetMetaSkillDir:
    """Tests for _get_meta_skill_dir."""

    def test_returns_meta_skill_path_in_package(self) -> None:
        """Returns <streamlit package>/.agents/meta-skill, distinct from content."""
        result = skills._get_meta_skill_dir()
        assert result.name == "meta-skill"
        assert result.parent.name == ".agents"
        # The meta-skill dir must be separate from the version-matched content
        # skills dir, so project-mode discovery never treats it as a content skill.
        assert result != skills._get_source_skills_dir()


class TestInstallGlobalSkillsMetaSkill:
    """Global install copies the bundled meta-skill from local disk (no network)."""

    def test_global_install_never_hits_network(
        self, runner: CliRunner, tmp_path: Path, mock_meta_skill_dir: Path
    ) -> None:
        """A global install must not open a network connection (any transport).

        Regression guard for issue #15933: the old implementation downloaded the
        skill from GitHub, which failed ~12% of the time on locked-down Windows.
        Block the network at the socket layer (rather than patching one HTTP
        client) so a reintroduced download via urllib, requests, httpx, urllib3,
        etc. all fail the test; the copy-from-local-disk install must still
        succeed with zero connections.
        """
        import socket

        home = tmp_path / "home"
        home.mkdir(parents=True)

        def _blocked(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("global install must not open a network connection")

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(
                skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir
            ),
            patch.object(socket.socket, "connect", _blocked),
            patch.object(socket.socket, "connect_ex", _blocked),
        ):
            result = runner.invoke(cli.main, ["skills", "-g", "-y"])

        assert result.exit_code == 0
        assert (
            home
            / ".agents"
            / "skills"
            / "developing-with-streamlit"
            / "scripts"
            / "discover.py"
        ).is_file()

    def test_global_install_missing_meta_skill_errors_without_leaking_path(
        self, runner: CliRunner, tmp_path: Path
    ) -> None:
        """A missing bundled meta-skill fails with a generic, path-free message."""
        home = tmp_path / "home"
        home.mkdir(parents=True)
        missing = tmp_path / "nonexistent-meta-skill"

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(skills, "_get_meta_skill_dir", return_value=missing),
        ):
            result = runner.invoke(cli.main, ["skills", "-g", "-y"])

        assert result.exit_code != 0
        assert "was not found" in result.output
        # The server-side absolute path must not leak into the user-facing error.
        assert str(missing) not in result.output

    def test_global_install_requires_discover_py_not_just_skill_md(
        self, runner: CliRunner, tmp_path: Path
    ) -> None:
        """SKILL.md alone is not enough — discover.py must be present too.

        The meta-skill's SKILL.md is inert without scripts/discover.py (it just
        routes the agent into that script). If a stripped wheel or a too-narrow
        package-data glob shipped SKILL.md only, the install must error rather
        than report success for a skill that fails the moment an agent runs it.
        """
        home = tmp_path / "home"
        home.mkdir(parents=True)
        # Meta-skill dir with SKILL.md but NO scripts/discover.py.
        meta_dir = tmp_path / "meta-skill"
        (meta_dir / "developing-with-streamlit").mkdir(parents=True)
        (meta_dir / "developing-with-streamlit" / "SKILL.md").write_text(
            "# Meta Skill\n", encoding="utf-8"
        )

        with (
            patch("pathlib.Path.home", return_value=home),
            patch.object(skills, "_get_meta_skill_dir", return_value=meta_dir),
        ):
            result = runner.invoke(cli.main, ["skills", "-g", "-y"])

        assert result.exit_code != 0
        assert "was not found" in result.output
        # Nothing should have been copied to the global target.
        assert not (home / ".agents" / "skills" / "developing-with-streamlit").exists()


class TestMetaSkillPackaging:
    """Guards that the vendored meta-skill files actually ship in the wheel."""

    _PROJECT_STARTER_FILES: Final[tuple[str, ...]] = (
        "pyproject.toml",
        ".gitignore",
        "AGENTS.template.md",
        "README.md",
        ".streamlit/config.toml",
        "streamlit_app.py",
        "app_pages/overview.py",
        "app_pages/explorer.py",
        "utils/__init__.py",
        "utils/data.py",
        "tests/test_data.py",
        "tests/test_app.py",
    )
    _DISALLOWED_CACHE_DIRS: Final[frozenset[str]] = frozenset(
        {
            ".ruff_cache",
            ".pytest_cache",
            ".mypy_cache",
            "__pycache__",
            ".venv",
        }
    )

    def test_package_data_globs_cover_vendored_meta_skill(self) -> None:
        """The setuptools ``package-data`` globs must match the published skill trees.

        Every other test reads the vendored files straight from the on-disk
        checkout, so they stay green even if the ``package-data`` globs were
        wrong or removed — the failure would only surface for real pip-installed
        users, exactly the "global install broken on a real machine" class this
        change exists to prevent. This asserts the declared globs, applied to the
        real package dir, include ``SKILL.md`` and ``scripts/discover.py`` and do
        not match files outside the published skill trees.
        """
        import glob as globmod
        import tomllib

        pyproject = Path(__file__).resolve().parents[3] / "pyproject.toml"
        if not pyproject.is_file():  # pragma: no cover - unusual layout
            pytest.skip("lib/pyproject.toml not found in this layout")

        with pyproject.open("rb") as pyproject_file:
            globs = tomllib.load(pyproject_file)["tool"]["setuptools"]["package-data"][
                "streamlit"
            ]
        # <streamlit pkg>/.agents/skills -> <streamlit pkg>
        pkg_dir = skills._get_source_skills_dir().parents[1]

        matched: set[str] = set()
        for pattern in globs:
            matched.update(
                Path(hit).as_posix()
                for hit in globmod.glob(pattern, root_dir=pkg_dir, recursive=True)
            )

        assert ".agents/meta-skill/developing-with-streamlit/SKILL.md" in matched
        assert (
            ".agents/meta-skill/developing-with-streamlit/scripts/discover.py"
            in matched
        )
        assert ".agents/skills/developing-with-streamlit/SKILL.md" in matched
        starter = (
            ".agents/skills/developing-with-streamlit/assets/templates/project-starter"
        )
        for rel_path in self._PROJECT_STARTER_FILES:
            assert f"{starter}/{rel_path}" in matched

        allowed_prefixes = (
            ".agents/meta-skill/developing-with-streamlit/",
            ".agents/skills/developing-with-streamlit/",
        )
        unexpected = [
            path
            for path in matched
            if path.startswith(".agents/") and not path.startswith(allowed_prefixes)
        ]
        assert unexpected == []

    def test_packaging_excludes_template_secrets_and_local_files(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Ignored secret files, local lockfiles, and caches under templates must never ship."""
        import glob as globmod
        import tomllib

        lib_dir = Path(__file__).resolve().parents[3]
        pyproject = lib_dir / "pyproject.toml"
        manifest_path = lib_dir / "MANIFEST.in"
        if not pyproject.is_file() or not manifest_path.is_file():  # pragma: no cover
            pytest.skip(
                "lib/pyproject.toml or lib/MANIFEST.in not found in this layout"
            )

        starter_rel = (
            ".agents/skills/developing-with-streamlit/assets/templates/project-starter"
        )
        pkg_dir = tmp_path / "streamlit"
        starter_dir = pkg_dir / starter_rel
        (starter_dir / ".streamlit").mkdir(parents=True)
        (starter_dir / ".streamlit/config.toml").write_text(
            "[theme]\n", encoding="utf-8"
        )
        (starter_dir / ".streamlit/secrets.toml").write_text(
            'token = "secret"\n', encoding="utf-8"
        )
        (starter_dir / ".env").write_text("SECRET=1\n", encoding="utf-8")
        (starter_dir / ".env.local").write_text("SECRET=2\n", encoding="utf-8")
        (starter_dir / "uv.lock").write_text("version = 1\n", encoding="utf-8")
        for cache_dir in (".ruff_cache", ".pytest_cache", ".mypy_cache", ".venv"):
            (starter_dir / cache_dir).mkdir()
            (starter_dir / cache_dir / "artifact.py").write_text(
                "x = 1\n", encoding="utf-8"
            )
        app_template_rel = ".agents/skills/developing-with-streamlit/assets/templates/apps/dashboard-revenue"
        app_template_dir = pkg_dir / app_template_rel
        (app_template_dir / ".venv").mkdir(parents=True)
        (app_template_dir / ".venv/pyvenv.cfg").write_text("x", encoding="utf-8")
        (app_template_dir / "uv.lock").write_text("version = 1\n", encoding="utf-8")
        (pkg_dir / "hello").mkdir(parents=True)
        (pkg_dir / "hello/demo.pyc").write_bytes(b"pyc")
        (pkg_dir / "static").mkdir(parents=True)
        (pkg_dir / "static/.DS_Store").write_bytes(b"ds")
        (pkg_dir / "py.typed").write_text("", encoding="utf-8")

        disallowed_rel_paths = (
            f"{starter_rel}/.streamlit/secrets.toml",
            f"{starter_rel}/.env",
            f"{starter_rel}/.env.local",
            f"{starter_rel}/uv.lock",
            f"{starter_rel}/.ruff_cache/artifact.py",
            f"{starter_rel}/.pytest_cache/artifact.py",
            f"{starter_rel}/.mypy_cache/artifact.py",
            f"{starter_rel}/.venv/artifact.py",
            f"{app_template_rel}/.venv/pyvenv.cfg",
            f"{app_template_rel}/uv.lock",
        )

        with pyproject.open("rb") as pyproject_file:
            globs = tomllib.load(pyproject_file)["tool"]["setuptools"]["package-data"][
                "streamlit"
            ]

        matched: set[str] = set()
        for pattern in globs:
            matched.update(
                Path(hit).as_posix()
                for hit in globmod.glob(pattern, root_dir=pkg_dir, recursive=True)
            )

        assert f"{starter_rel}/.streamlit/config.toml" in matched
        for rel_path in disallowed_rel_paths:
            assert rel_path not in matched

        try:
            from setuptools.command.egg_info import FileList
        except ImportError:  # pragma: no cover - env-dependent
            pytest.skip("setuptools not installed")

        monkeypatch.chdir(tmp_path)
        file_list = FileList()
        file_list.findall()
        for raw_line in manifest_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith("#"):
                file_list.process_template_line(line)

        shipped = {Path(path).as_posix() for path in file_list.files}
        assert f"streamlit/{starter_rel}/.streamlit/config.toml" in shipped
        for rel_path in disallowed_rel_paths:
            assert f"streamlit/{rel_path}" not in shipped
        assert "streamlit/hello/demo.pyc" not in shipped
        assert "streamlit/static/.DS_Store" not in shipped

    @pytest.mark.slow
    def test_built_wheel_contains_vendored_meta_skill(self, tmp_path: Path) -> None:
        """A real built wheel must contain the published skill trees only.

        The glob-match test above checks the declared package-data patterns
        against on-disk files, but not that the build backend actually ships
        them in the wheel (MANIFEST/include-package-data/backend quirks could
        still drop a file). A missing ``discover.py`` would break every global
        install deterministically — the exact failure this change removes — so
        build the wheel and assert both files are inside it, and that
        repo-only files under ``.agents`` are not.

        Also assert the templates' ``.streamlit/config.toml`` files are in the
        wheel. Python's default glob skips hidden directories, so a package-data
        pattern alone can omit those sample themes.
        """
        import shutil
        import zipfile

        lib_dir = Path(__file__).resolve().parents[3]  # .../lib
        if not (lib_dir / "pyproject.toml").is_file():  # pragma: no cover
            pytest.skip("lib/pyproject.toml not found in this layout")

        # A stale lib/build from a previous wheel can leak files that the
        # current MANIFEST/package-data no longer include.
        shutil.rmtree(lib_dir / "build", ignore_errors=True)

        out_dir = tmp_path / "dist"
        # --no-isolation reuses the current env's build backend (setuptools is
        # already installed), so this is a fast file-copy+zip, not a full env
        # bootstrap. Skip gracefully if the build tooling is unavailable.
        build = subprocess.run(
            [
                sys.executable,
                "-m",
                "build",
                "--wheel",
                "--no-isolation",
                "--outdir",
                str(out_dir),
                str(lib_dir),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if build.returncode != 0:  # pragma: no cover - env-dependent
            pytest.skip(f"wheel build unavailable here: {build.stderr[-400:]}")

        wheels = list(out_dir.glob("*.whl"))
        assert wheels, "no wheel was produced"
        names = zipfile.ZipFile(wheels[0]).namelist()
        meta = "streamlit/.agents/meta-skill/developing-with-streamlit"
        content = "streamlit/.agents/skills/developing-with-streamlit"
        assert f"{meta}/SKILL.md" in names
        assert f"{meta}/scripts/discover.py" in names
        assert f"{content}/SKILL.md" in names
        apps = f"{content}/assets/templates/apps"
        assert f"{apps}/dashboard-metrics/.streamlit/config.toml" in names
        assert f"{apps}/dashboard-revenue/.streamlit/config.toml" in names
        assert f"{apps}/compute-demand-simulator/.streamlit/config.toml" in names
        # These templates import helper modules next to their entrypoints.
        for template, modules in (
            ("dashboard-revenue", ("components", "charts", "data")),
            ("compute-demand-simulator", ("model",)),
            ("act-review-queue", ("store", "review")),
            ("chat-analyst", ("agent",)),
        ):
            for module in modules:
                assert f"{apps}/{template}/{module}.py" in names

        starter = f"{content}/assets/templates/project-starter"
        for rel_path in self._PROJECT_STARTER_FILES:
            assert f"{starter}/{rel_path}" in names

        # Ensure local dev caches never leak into the wheel under .agents/.
        cache_leaks = [
            name
            for name in names
            if name.startswith("streamlit/.agents/")
            and not self._DISALLOWED_CACHE_DIRS.isdisjoint(Path(name).parts)
        ]
        assert cache_leaks == []

        allowed_prefixes = (f"{meta}/", f"{content}/")
        unexpected = [
            name
            for name in names
            if name.startswith("streamlit/.agents/")
            and not name.endswith("/")
            and not name.startswith(allowed_prefixes)
        ]
        assert unexpected == []

    @pytest.mark.parametrize(
        ("template", "theme"),
        [
            ("dashboard-metrics", "dense-dashboard"),
            ("dashboard-revenue", "bi-dashboard"),
            ("compute-demand-simulator", "warm-editorial"),
        ],
    )
    def test_template_theme_matches_preset(self, template: str, theme: str) -> None:
        """A template's config.toml must stay a copy of its theme preset.

        The sample may add a provenance comment; compare bodies after stripping
        leading comments so the two theme files cannot drift silently.
        """
        skill_root = (
            Path(__file__).resolve().parents[3]
            / "streamlit"
            / ".agents"
            / "skills"
            / "developing-with-streamlit"
        )
        sample = (
            skill_root
            / "assets"
            / "templates"
            / "apps"
            / template
            / ".streamlit"
            / "config.toml"
        )
        source = (
            skill_root / "assets" / "templates" / "themes" / "configs" / f"{theme}.toml"
        )
        assert sample.is_file()
        assert source.is_file()

        def strip_leading_comments(text: str) -> str:
            lines = text.splitlines()
            while lines and (not lines[0].strip() or lines[0].lstrip().startswith("#")):
                lines.pop(0)
            return "\n".join(lines)

        assert strip_leading_comments(sample.read_text(encoding="utf-8")) == (
            strip_leading_comments(source.read_text(encoding="utf-8"))
        )


class TestVendoredMetaSkillDiscovery:
    """Compatibility contract: the vendored discover.py resolves bundled content."""

    def test_discover_py_resolves_bundled_content_skill(self, tmp_path: Path) -> None:
        """Running the vendored meta-skill ``discover.py`` resolves the installed
        Streamlit's bundled content ``SKILL.md``.

        This is the contract the global install (and any frozen external copy of
        the meta-skill) depends on: ``discover.py`` must find
        ``<streamlit>/.agents/skills/developing-with-streamlit/SKILL.md``. Runs
        under the test interpreter (which has Streamlit installed), so no network
        and no reliance on the download path.
        """
        discover_py = (
            skills._get_meta_skill_dir()
            / "developing-with-streamlit"
            / "scripts"
            / "discover.py"
        )
        content_skill = (
            skills._get_source_skills_dir() / "developing-with-streamlit" / "SKILL.md"
        )
        if not discover_py.is_file() or not content_skill.is_file():
            pytest.skip(
                "vendored meta-skill or bundled content not present in this install"
            )

        # With no project environment and nothing activated, discover.py falls
        # back to the interpreter running it, which has Streamlit. An inherited
        # PYTHONPATH could point that lookup at another Streamlit copy.
        unset = {"VIRTUAL_ENV", "CONDA_PREFIX", "UV_PROJECT_ENVIRONMENT", "PYTHONPATH"}
        env = {key: value for key, value in os.environ.items() if key not in unset}
        result = subprocess.run(
            [sys.executable, str(discover_py), "--project-dir", str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            env=env,
        )

        assert result.returncode == 0, result.stderr
        assert os.path.realpath(result.stdout.strip()) == os.path.realpath(
            content_skill
        )


@pytest.mark.parametrize(
    "install",
    [skills._install_skill_symlink, skills._install_skill_copy],
    ids=["symlink", "copy"],
)
def test_install_skips_symlink_not_named_after_a_bundled_skill(
    tmp_path: Path, mock_source_skills_dir: Path, install: Callable[..., object]
) -> None:
    """A symlink whose name is not a bundled skill is someone else's: it is
    skipped and left pointing where it did.
    """
    _skip_if_symlinks_not_supported(tmp_path)
    target_dir = tmp_path / "skills"
    target_dir.mkdir()
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    target = target_dir / "developing-with-streamlit"
    target.symlink_to(unrelated, target_is_directory=True)
    result = skills._InstallResult()

    install(
        "developing-with-streamlit",
        mock_source_skills_dir,
        target_dir,
        result,
        {"another-bundled-skill"},
    )

    assert target.resolve() == unrelated.resolve()
    assert len(result.skipped) == 1
    assert result.skipped[0].endswith("(existing symlink)")
    assert not result.installed


def test_symlink_install_replaces_owned_symlink_that_cannot_be_resolved(
    tmp_path: Path, mock_source_skills_dir: Path
) -> None:
    """A Streamlit-owned symlink whose resolution fails is replaced by a link
    to the bundled source rather than aborting the install.
    """
    _skip_if_symlinks_not_supported(tmp_path)
    target_dir = tmp_path / "project" / ".agents" / "skills"
    target_dir.mkdir(parents=True)
    target = target_dir / "developing-with-streamlit"
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    target.symlink_to(unrelated, target_is_directory=True)
    real_resolve = Path.resolve

    def resolve(path: Path, *args: Any, **kwargs: Any) -> Path:
        if path == target:
            raise OSError(errno.ELOOP, "Too many levels of symbolic links")
        return real_resolve(path, *args, **kwargs)

    result = skills._InstallResult()
    with patch.object(Path, "resolve", autospec=True, side_effect=resolve):
        success = skills._install_skill_symlink(
            "developing-with-streamlit",
            mock_source_skills_dir,
            target_dir,
            result,
            {"developing-with-streamlit"},
        )

    assert success
    assert len(result.installed) == 1
    assert not result.up_to_date
    assert (
        target.resolve()
        == (mock_source_skills_dir / "developing-with-streamlit").resolve()
    )


def test_symlink_install_uses_absolute_source_when_no_relative_path_exists(
    tmp_path: Path, mock_source_skills_dir: Path
) -> None:
    """When no relative path links the target to the source, such as across
    Windows drives, the symlink points at the absolute resolved source.
    """
    _skip_if_symlinks_not_supported(tmp_path)
    target_dir = tmp_path / "project" / ".agents" / "skills"
    source = mock_source_skills_dir / "developing-with-streamlit"
    result = skills._InstallResult()

    with patch.object(
        skills.os.path,
        "relpath",
        side_effect=ValueError("path is on mount 'C:', start on mount 'D:'"),
    ):
        success = skills._install_skill_symlink(
            "developing-with-streamlit",
            mock_source_skills_dir,
            target_dir,
            result,
            {"developing-with-streamlit"},
        )

    target = target_dir / "developing-with-streamlit"
    assert success
    assert os.readlink(target) == os.path.realpath(source)


def test_copy_install_clears_stale_temp_dir_before_replacing(
    tmp_path: Path, mock_source_skills_dir: Path
) -> None:
    """A temp dir left by an interrupted update is discarded, so none of its
    files leak into the replaced skill.
    """
    target_dir = tmp_path / "target" / "skills"
    target = target_dir / "developing-with-streamlit"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("# Old version\n", encoding="utf-8")
    stale_temp = target_dir / ".developing-with-streamlit.tmp"
    stale_temp.mkdir()
    (stale_temp / "stale.txt").write_text("leftover", encoding="utf-8")
    result = skills._InstallResult()

    with patch("pathlib.Path.home", return_value=tmp_path):
        skills._install_skill_copy(
            "developing-with-streamlit",
            mock_source_skills_dir,
            target_dir,
            result,
            {"developing-with-streamlit"},
        )

    assert sorted(p.name for p in target.iterdir()) == ["SKILL.md"]
    assert (target / "SKILL.md").read_text(encoding="utf-8") == "# Test Skill\n"
    assert not stale_temp.exists()
    assert len(result.installed) == 1


def test_copy_install_failing_mid_copy_removes_partial_temp_and_keeps_old(
    tmp_path: Path, mock_source_skills_dir: Path
) -> None:
    """A copy that fails partway into the temp dir removes the partial temp
    copy, keeps the working installation, and records the errno's reason.
    """
    target_dir = tmp_path / "target" / "skills"
    target = target_dir / "developing-with-streamlit"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("# Old version\n", encoding="utf-8")
    temp = target_dir / ".developing-with-streamlit.tmp"

    def partial_copy(source: Path, destination: Path) -> None:
        Path(destination).mkdir()
        (Path(destination) / "SKILL.md").write_text("# Part", encoding="utf-8")
        raise OSError(errno.ENOSPC, "No space left on device")

    result = skills._InstallResult()
    with (
        patch("pathlib.Path.home", return_value=tmp_path),
        patch.object(skills.shutil, "copytree", side_effect=partial_copy),
    ):
        skills._install_skill_copy(
            "developing-with-streamlit",
            mock_source_skills_dir,
            target_dir,
            result,
            {"developing-with-streamlit"},
        )

    assert (target / "SKILL.md").read_text(encoding="utf-8") == "# Old version\n"
    assert not temp.exists()
    assert result.write_reasons == {"write_no_space"}
    assert not result.installed


def test_copy_install_keeps_temp_copy_when_swap_fails_after_old_is_removed(
    tmp_path: Path, mock_source_skills_dir: Path
) -> None:
    """When the old copy is already gone and the rename fails, the complete temp
    copy is kept, so the user is not left without any skill.
    """
    target_dir = tmp_path / "target" / "skills"
    target = target_dir / "developing-with-streamlit"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("# Old version\n", encoding="utf-8")
    temp = target_dir / ".developing-with-streamlit.tmp"
    result = skills._InstallResult()

    with (
        patch("pathlib.Path.home", return_value=tmp_path),
        patch.object(
            skills.Path,
            "rename",
            side_effect=OSError(errno.EACCES, "Permission denied"),
        ),
    ):
        skills._install_skill_copy(
            "developing-with-streamlit",
            mock_source_skills_dir,
            target_dir,
            result,
            {"developing-with-streamlit"},
        )

    assert not target.exists()
    assert (temp / "SKILL.md").read_text(encoding="utf-8") == "# Test Skill\n"
    assert any("copy failed" in entry for entry in result.errored)


def test_global_install_fails_when_no_target_was_written(
    tmp_path: Path, mock_meta_skill_dir: Path
) -> None:
    """If every target fails, the install fails even when none of them is the
    authoritative one, instead of reporting a silent success.
    """
    home = tmp_path / "home"
    home.mkdir()

    with (
        patch("pathlib.Path.home", return_value=home),
        patch.object(skills, "_get_meta_skill_dir", return_value=mock_meta_skill_dir),
        patch.object(
            skills,
            "_authoritative_global_target_dir",
            return_value=tmp_path / "not-a-target",
        ),
        patch.object(
            skills.shutil,
            "copytree",
            side_effect=OSError(errno.EACCES, "Permission denied"),
        ),
        pytest.raises(skills.InstallError) as exc,
    ):
        skills._install_global_skills(yes=True)

    assert exc.value.reason == "write_denied"
    assert ".agents/skills" in exc.value.format_message().replace("\\", "/")
