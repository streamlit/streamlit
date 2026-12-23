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

"""Implementation of the ``streamlit init`` CLI command."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

import click

import streamlit

_TemplateName = Literal["simple", "advanced"]

_DEFAULT_PROJECT_NAME: Final = "my-app"
_DEFAULT_APP_TITLE: Final = "My app"
_TEMPLATE_NAMES: Final[tuple[_TemplateName, ...]] = ("simple", "advanced")
_IGNORED_EMPTY_DIR_ENTRIES: Final[frozenset[str]] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        ".DS_Store",
        "Thumbs.db",
        ".python-version",
        ".vscode",
        ".idea",
    }
)
# Skip caches, lockfiles, and secrets that an editable checkout of
# project-starter/ can contain. lib/MANIFEST.in already keeps them out of wheels.
# Stored lowercase for case-insensitive matching on macOS/Windows filesystems.
_SKIPPED_TEMPLATE_ENTRIES: Final[frozenset[str]] = frozenset(
    {
        ".git",
        "__pycache__",
        ".ruff_cache",
        ".pytest_cache",
        ".mypy_cache",
        ".venv",
        ".ds_store",
        "htmlcov",
        "uv.lock",
        ".coverage",
        "secrets.toml",
        ".env",
    }
)
_SKIPPED_TEMPLATE_SUFFIXES: Final[frozenset[str]] = frozenset({".pyc", ".pyo", ".pyd"})
# Must stay in sync with assets/templates/project-starter/{pyproject.toml,README.md}.
_STARTER_PACKAGE_NAME_LINE: Final = 'name = "streamlit-project-starter"'
_STARTER_README_HEADING: Final = "# Streamlit project starter"


@dataclass(frozen=True)
class _ProjectTarget:
    """Resolved target paths and derived names for a scaffolded project.

    ``project_dir`` is the filesystem path to write into; ``display_dir`` is
    the path string printed in next-step instructions (such as ``"."`` or the
    caller's argument).
    """

    project_dir: Path
    display_dir: str
    package_name: str
    app_title: str


def _get_project_starter_dir() -> Path:
    """Return the bundled ``project-starter`` template directory."""
    package_dir = Path(streamlit.__file__).resolve().parent
    return (
        package_dir
        / ".agents"
        / "skills"
        / "developing-with-streamlit"
        / "assets"
        / "templates"
        / "project-starter"
    )


def _normalize_package_name(raw_name: str) -> str:
    """Convert a project name into a lowercase, hyphen-separated slug for pyproject.toml."""
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", raw_name).strip("-").lower()
    if not slug:
        return _DEFAULT_PROJECT_NAME
    # A project named "streamlit" cannot also depend on the "streamlit" package.
    if slug == "streamlit":
        return "streamlit-app"
    return slug


def _format_app_title(raw_name: str) -> str:
    """Convert a project or directory name into a display title.

    Preserves explicit casing for titles without hyphens or underscores (such
    as ``"Sales Dashboard"`` or ``"MyApp"``); otherwise normalizes separators
    to spaces and capitalizes the first character.
    """
    stripped = raw_name.strip()
    if (
        stripped
        and "-" not in stripped
        and "_" not in stripped
        and any(ch.isupper() for ch in stripped)
    ):
        return stripped

    words = [part for part in re.split(r"[-_\s]+", stripped) if part]
    if not words:
        return _DEFAULT_APP_TITLE
    joined = " ".join(words)
    return joined[0].upper() + joined[1:]


def _is_dir_effectively_empty(path: Path) -> bool:
    """Return True if ``path`` is missing or contains only ignored workspace metadata.

    Unreadable directories count as non-empty so ``init`` creates a subdirectory
    instead of writing in place.
    """
    if not path.exists():
        return True
    try:
        return all(entry.name in _IGNORED_EMPTY_DIR_ENTRIES for entry in path.iterdir())
    except OSError:
        return False


def _resolve_target(directory: str | None, *, interactive: bool) -> _ProjectTarget:
    """Determine the target directory and derived names for the project.

    - Explicit ``directory``: scaffold into that path and derive names from its
      resolved basename.
    - No ``directory`` in an empty cwd: scaffold in place.
    - No ``directory`` in a non-empty cwd: create a subdirectory named after
      the project name (prompted interactively, or ``my-app`` by default).
    """
    if directory is not None:
        if not directory.strip():
            raise click.ClickException(
                "DIRECTORY cannot be empty. "
                "Pass '.' to initialize in the current directory."
            )
        project_dir = Path(directory)
        # Resolve "." or relative paths so we get the real directory name.
        raw_name = project_dir.resolve().name
        return _ProjectTarget(
            project_dir=project_dir,
            display_dir=directory,
            package_name=_normalize_package_name(raw_name),
            app_title=_format_app_title(raw_name),
        )

    cwd = Path.cwd()
    cwd_empty = _is_dir_effectively_empty(cwd)
    default_name = cwd.name if cwd_empty else _DEFAULT_PROJECT_NAME

    if interactive:
        raw_name = (
            click.prompt("Project name", default=default_name).strip() or default_name
        )
    else:
        raw_name = default_name

    package_name = _normalize_package_name(raw_name)
    app_title = _format_app_title(raw_name)
    if cwd_empty:
        return _ProjectTarget(cwd, ".", package_name, app_title)

    child_dir = cwd / package_name
    if os.path.lexists(child_dir):
        raise click.ClickException(
            f"Target path {package_name} already exists. "
            f"Pass {package_name} as DIRECTORY explicitly or choose a different project name."
        )
    return _ProjectTarget(child_dir, package_name, package_name, app_title)


def _prompt_template() -> _TemplateName:
    """Prompt the user to choose between the simple and advanced templates."""
    click.echo()
    click.echo("Choose a project template:")
    click.echo(
        f"  {click.style('[s]', fg='cyan', bold=True)} "
        f"Simple {click.style('(default)', fg='green')} - "
        "single-file app with minimal pyproject.toml"
    )
    click.echo(
        f"  {click.style('[a]', fg='cyan', bold=True)} "
        "Advanced - "
        "multipage project with Ruff, ty, pytest, and AGENTS.md"
    )
    click.echo()

    while True:
        choice = (
            click.prompt("Template", default="s", show_default=True).strip().lower()
        )
        if choice in {"", "s", "simple"}:
            return "simple"
        if choice in {"a", "advanced"}:
            return "advanced"
        click.echo("Invalid choice. Enter 's' for simple or 'a' for advanced.")


def _resolve_template(template: str | None, *, interactive: bool) -> _TemplateName:
    """Resolve the template from an explicit flag, interactive prompt, or default."""
    if template is not None:
        normalized = template.strip().lower()
        if normalized == "simple":
            return "simple"
        if normalized == "advanced":
            return "advanced"
        valid = ", ".join(_TEMPLATE_NAMES)
        raise click.ClickException(
            f"Unknown template {template!r}. Expected one of: {valid}."
        )

    if interactive:
        return _prompt_template()
    return "simple"


def _build_simple_files(package_name: str, app_title: str) -> dict[Path, str]:
    """Build files for the ``simple`` single-file project template."""
    pyproject = (
        "[project]\n"
        f"name = {json.dumps(package_name)}\n"
        'version = "0.1.0"\n'
        'requires-python = ">=3.11"\n'
        "dependencies = [\n"
        '    "streamlit",\n'
        "]\n\n"
        "[tool.uv]\n"
        "package = false\n"
    )

    gitignore = (
        "# Streamlit secrets & local environment\n"
        ".streamlit/secrets.toml\n"
        ".env\n"
        ".env.*\n"
        "!.env.example\n\n"
        "# Python & tooling\n"
        ".venv/\n"
        "__pycache__/\n"
        "*.py[cod]\n\n"
        "# OS\n"
        ".DS_Store\n"
        "Thumbs.db\n"
    )

    # ensure_ascii=False preserves non-BMP characters (such as emoji) instead of
    # emitting UTF-16 surrogate escapes that Python string literals do not recombine.
    quoted_title = json.dumps(app_title, ensure_ascii=False)
    app_py = (
        "import streamlit as st\n\n"
        f"st.set_page_config(page_title={quoted_title})\n\n"
        f'st.title({quoted_title}, icon=":material/rocket_launch:")\n'
        "st.markdown(\n"
        '    "Let\'s start building! For help and inspiration, head over to "\n'
        '    "[docs.streamlit.io](https://docs.streamlit.io/)."\n'
        ")\n"
    )

    return {
        Path("pyproject.toml"): pyproject,
        Path(".gitignore"): gitignore,
        Path("streamlit_app.py"): app_py,
    }


def _should_skip_template_path(rel_path: Path) -> bool:
    """Return True if a file under ``project-starter/`` is a local cache, lockfile, or secret."""
    if any(part.lower() in _SKIPPED_TEMPLATE_ENTRIES for part in rel_path.parts):
        return True
    if rel_path.suffix.lower() in _SKIPPED_TEMPLATE_SUFFIXES:
        return True
    name_lower = rel_path.name.lower()
    return name_lower.startswith(".env.") and name_lower != ".env.example"


def _build_advanced_files(package_name: str, app_title: str) -> dict[Path, str]:
    """Load and customize files from the bundled ``project-starter`` template."""
    starter_dir = _get_project_starter_dir()
    if not starter_dir.is_dir():
        raise click.ClickException(
            f"Bundled project-starter template not found at {starter_dir}."
        )

    files: dict[Path, str] = {}
    for root, dirnames, filenames in os.walk(starter_dir):
        root_path = Path(root)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d.lower() not in _SKIPPED_TEMPLATE_ENTRIES
            and not (root_path / d).is_symlink()
        )
        for filename in sorted(filenames):
            source_path = root_path / filename
            if source_path.is_symlink() or not source_path.is_file():
                continue
            rel_path = source_path.relative_to(starter_dir)
            if _should_skip_template_path(rel_path):
                continue

            # Rename AGENTS.template.md to AGENTS.md; the wheel stores the template
            # suffix so coding agents do not auto-load it from site-packages.
            target_rel = (
                Path("AGENTS.md")
                if rel_path == Path("AGENTS.template.md")
                else rel_path
            )
            content = source_path.read_text(encoding="utf-8")

            if target_rel == Path("pyproject.toml"):
                content = content.replace(
                    _STARTER_PACKAGE_NAME_LINE,
                    f"name = {json.dumps(package_name)}",
                    1,
                )
            elif target_rel == Path("README.md"):
                content = content.replace(
                    _STARTER_README_HEADING,
                    f"# {app_title}",
                    1,
                )

            files[target_rel] = content

    if not files:  # pragma: no cover - defensive
        raise click.ClickException(
            f"Bundled project-starter template at {starter_dir} is empty."
        )
    return files


def _quote_shell_arg(arg: str) -> str:
    """Quote a shell argument for the current platform."""
    if sys.platform == "win32":
        # cmd.exe treats single quotes literally, so double-quote only when needed.
        if not arg or any(ch.isspace() or ch in '&|<>^"%' for ch in arg):
            escaped = arg.replace('"', '\\"')
            return f'"{escaped}"'
        return arg
    return shlex.quote(arg)


def _print_next_steps(
    display_dir: str,
    template: _TemplateName,
    *,
    has_uv: bool,
) -> None:
    """Print the created directory and next commands, adapting to ``uv`` availability."""
    click.echo()
    click.secho("✨ Created new Streamlit app in ", nl=False)
    click.secho(display_dir, fg="blue")

    steps: list[str] = []
    if display_dir != ".":
        steps.append(f"cd {_quote_shell_arg(display_dir)}")
    if has_uv and template == "advanced":
        steps.append("uv sync")
    steps.append(
        "uv run streamlit run streamlit_app.py"
        if has_uv
        else "streamlit run streamlit_app.py"
    )
    click.echo("🚀 Run it with:")
    for step in steps:
        click.secho(f"   {step}", fg="blue")

    if template == "advanced":
        # Omit --yes so users confirm the resolved project root if the new
        # directory sits inside an enclosing Git repo without its own .git.
        skills_cmd = "uv run streamlit skills" if has_uv else "streamlit skills"
        skills_label = (
            "🤖 Optional (for AI coding agents): "
            if display_dir == "."
            else f"🤖 Optional (run inside {display_dir} for AI coding agents): "
        )
        click.echo(skills_label, nl=False)
        click.secho(skills_cmd, fg="blue")


def _validate_target_paths(
    target: _ProjectTarget,
    planned_files: dict[Path, str],
    *,
    force: bool,
) -> None:
    """Raise before any write if a required parent escapes ``project_dir`` or a file collides."""
    resolved_root = target.project_dir.resolve()

    # Check shallower directories first so errors name the outermost offending path.
    parent_rels = sorted(
        {
            parent
            for rel_path in planned_files
            for parent in rel_path.parents
            if parent != Path(".")
        },
        key=lambda p: (len(p.parts), p.as_posix()),
    )
    for parent_rel in parent_rels:
        parent_path = target.project_dir / parent_rel
        # Resolve any existing entry (including Windows directory junctions,
        # which do not satisfy Path.is_symlink()) to catch escapes outside project_dir.
        if os.path.lexists(parent_path):
            try:
                resolved_parent = parent_path.resolve()
            except (OSError, RuntimeError) as e:
                raise click.ClickException(
                    f"Cannot resolve linked directory in {target.display_dir}: "
                    f"{parent_rel.as_posix()}."
                ) from e
            if not resolved_parent.is_relative_to(resolved_root):
                raise click.ClickException(
                    f"Refusing to write through linked directory outside "
                    f"{target.display_dir}: {parent_rel.as_posix()}."
                )
            if not parent_path.is_dir():
                raise click.ClickException(
                    f"Cannot create directory {parent_rel.as_posix()} in "
                    f"{target.display_dir}: a non-directory already exists at that path."
                )

    for rel_path in planned_files:
        dest_path = target.project_dir / rel_path
        if dest_path.is_dir() and not dest_path.is_symlink():
            raise click.ClickException(
                f"Cannot write file {rel_path.as_posix()} in "
                f"{target.display_dir}: a directory already exists at that path."
            )

    # Check is_symlink() too so broken symlinks count as conflicts instead of
    # letting write_text() create targets outside project_dir.
    conflicts = sorted(
        rel_path.as_posix()
        for rel_path in planned_files
        if (target.project_dir / rel_path).exists()
        or (target.project_dir / rel_path).is_symlink()
    )
    if conflicts and not force:
        conflict_list = ", ".join(conflicts)
        raise click.ClickException(
            f"Refusing to overwrite existing files in {target.display_dir}: "
            f"{conflict_list}. Pass --force to overwrite or choose a different target directory."
        )


def _is_interactive() -> bool:
    """Return True when stdin is attached to an interactive terminal."""
    return sys.stdin.isatty()


def init_project(
    *,
    directory: str | None = None,
    template: str | None = None,
    yes: bool = False,
    force: bool = False,
) -> Path | None:
    """Scaffold a new Streamlit project and optionally return the app path to run.

    Parameters
    ----------
    directory
        Target directory to initialize. When ``None``, uses the current
        directory if it is empty or creates a subdirectory named after the
        project name (prompted interactively, or ``my-app`` by default).
    template
        Template preset: ``"simple"`` or ``"advanced"``. When ``None``, prompts
        interactively in a TTY and defaults to ``"simple"`` otherwise.
    yes
        When ``True``, skip all prompts, use defaults, and do not launch the app.
        Non-interactive terminals behave the same way.
    force
        When ``True``, allow overwriting existing files in the target directory.

    Returns
    -------
    Path | None
        Path to the created ``streamlit_app.py`` when the user confirms running
        it immediately; otherwise ``None``.
    """
    interactive = not yes and _is_interactive()

    target = _resolve_target(directory, interactive=interactive)
    selected_template = _resolve_template(template, interactive=interactive)

    planned_files = (
        _build_advanced_files(target.package_name, target.app_title)
        if selected_template == "advanced"
        else _build_simple_files(target.package_name, target.app_title)
    )

    _validate_target_paths(target, planned_files, force=force)

    try:
        target.project_dir.mkdir(exist_ok=True, parents=True)
    except OSError as e:
        raise click.ClickException(f"Failed to create directory: {e}") from e

    try:
        for rel_path, content in planned_files.items():
            dest_path = target.project_dir / rel_path
            dest_path.parent.mkdir(exist_ok=True, parents=True)
            if force:
                # Unlink symlinks so --force replaces the link rather than writing through it.
                if dest_path.is_symlink():
                    dest_path.unlink()
                dest_path.write_text(content, encoding="utf-8")
            else:
                with dest_path.open("x", encoding="utf-8") as f:
                    f.write(content)
    except OSError as e:
        raise click.ClickException(f"Failed to write project files: {e}") from e

    _print_next_steps(
        target.display_dir,
        selected_template,
        has_uv=shutil.which("uv") is not None,
    )

    if interactive and click.confirm("❓ Run the app now?", default=True):
        return target.project_dir / "streamlit_app.py"
    return None
