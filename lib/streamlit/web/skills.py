# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

"""Implementation of the `streamlit skills` CLI command."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import shutil
import stat
import sys
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

import click

import streamlit
from streamlit import env_util
from streamlit.logger import get_logger

if TYPE_CHECKING:
    from collections.abc import Iterator

_LOGGER: Final = get_logger(__name__)

# Skill name installed in global mode
_GLOBAL_SKILL_NAME: Final[str] = "developing-with-streamlit"

# The full vocabulary of install-failure causes. Closed so the reason is safe to emit
# as a telemetry label, and a Literal so mypy rejects a typo'd or ad-hoc reason at the
# raise site rather than silently minting a label no query knows about.
_InstallFailureReason = Literal[
    "conflict",  # A pre-existing file or foreign symlink we won't overwrite.
    "incomplete",  # Project symlinks failed and the global fallback was cancelled.
    "no_skills",  # The bundled skills dir exists but contains nothing installable.
    "non_interactive",  # No TTY to prompt on and --yes wasn't passed.
    "source_missing",  # The bundled skills dir is absent from the installation.
    "source_incomplete",  # The dir is present but a required file is missing.
    "symlinks_unsupported",  # Project install needs symlinks; this OS won't make them.
    "write_denied",  # Permissions, or a read-only filesystem.
    "write_locked",  # Another process holds the path (antivirus, sync clients).
    "write_name_too_long",  # The path exceeded the OS limit (Windows MAX_PATH).
    "write_no_space",  # Out of disk, or over a quota.
    "write_failed",  # A write failed for a reason none of the above cover.
]

# Why a project install was rerouted to a global copy. Split finely because most
# Windows users take this path and then SUCCEED, so this - not the failure vocabulary
# above - is where their diagnostic signal lives, and only the first is a cause a user
# can fix themselves.
_FallbackReason = Literal[
    "symlinks_no_privilege",  # Windows Developer Mode off (ERROR_PRIVILEGE_NOT_HELD).
    "symlinks_denied",  # Permissions on the project dir refused the probe.
    "symlinks_unsupported",  # The filesystem/OS has no directory symlinks.
    "symlink_failed",  # Pre-check passed, then an individual link would not lay.
]

# OSError.errno -> reason. Built by name so a platform missing one of these (they
# are not all defined everywhere) simply omits it rather than failing at import.
_ERRNO_GROUPS: Final[tuple[tuple[tuple[str, ...], _InstallFailureReason], ...]] = (
    (("EACCES", "EPERM", "EROFS"), "write_denied"),
    # EFBIG is deliberately absent: a file-size limit is not out of space.
    (("ENOSPC", "EDQUOT"), "write_no_space"),
    # EAGAIN belongs here on retry semantics rather than locking specifically.
    (("EBUSY", "EAGAIN", "ETXTBSY"), "write_locked"),
    (("ENAMETOOLONG",), "write_name_too_long"),
)
_WRITE_REASON_BY_ERRNO: Final[dict[int, _InstallFailureReason]] = {
    code: reason
    for names, reason in _ERRNO_GROUPS
    for name in names
    if (code := getattr(errno, name, None)) is not None
}

# Consulted BEFORE errno: CPython's mapping is lossy in the one direction that would
# mislead us. A sharing violation (antivirus or a sync client holding the file) arrives
# as EACCES, so trusting errno on Windows sends us after folder ACLs when the fix is to
# retry.
_WRITE_REASON_BY_WINERROR: Final[dict[int, _InstallFailureReason]] = {
    5: "write_denied",  # ERROR_ACCESS_DENIED
    19: "write_denied",  # ERROR_WRITE_PROTECT
    32: "write_locked",  # ERROR_SHARING_VIOLATION
    33: "write_locked",  # ERROR_LOCK_VIOLATION
    39: "write_no_space",  # ERROR_HANDLE_DISK_FULL
    112: "write_no_space",  # ERROR_DISK_FULL
    206: "write_name_too_long",  # ERROR_FILENAME_EXCED_RANGE
}


def classify_write_error(error: OSError) -> _InstallFailureReason:
    """Map a filesystem ``OSError`` to a bounded, actionable failure reason.

    Only the error *class* is used, never the message, which can embed an absolute
    server path - so the result stays safe to emit as a telemetry label. An
    unrecognised code stays the generic ``"write_failed"`` rather than being guessed
    into a specific bucket that would point at the wrong fix.
    """
    winerror = getattr(error, "winerror", None)
    if isinstance(winerror, int) and winerror in _WRITE_REASON_BY_WINERROR:
        return _WRITE_REASON_BY_WINERROR[winerror]
    if error.errno is not None and error.errno in _WRITE_REASON_BY_ERRNO:
        return _WRITE_REASON_BY_ERRNO[error.errno]
    return "write_failed"


class InstallError(click.ClickException):
    """A skills-install failure carrying a stable machine-readable ``reason`` code.

    The backend-operation handler forwards the ``reason`` to the client, which emits
    it as a telemetry label suffix - hence the fixed :data:`_InstallFailureReason`
    vocabulary, never user input. Behaves like a plain ``click.ClickException``
    otherwise, so raising it changes nothing a user sees.
    """

    def __init__(self, message: str, *, reason: _InstallFailureReason) -> None:
        super().__init__(message)
        self.reason = reason


def _generate_gitignore_snippet(
    skills: list[str], target_dirs: list[Path], project_root: Path
) -> str:
    """Generate a .gitignore snippet for installed skills.

    Creates entries for each skill in each target directory, using paths
    relative to the project root.
    """
    lines = ["# Streamlit agent skills (environment-specific symlinks)"]
    for target_dir in target_dirs:
        try:
            rel_dir = target_dir.relative_to(project_root)
        except ValueError:
            rel_dir = target_dir
        lines.extend(f"{rel_dir}/{skill_name}" for skill_name in skills)
    return "\n".join(lines)


@dataclass
class _InstallResult:
    """Result of a skill installation attempt."""

    installed: list[str] = field(default_factory=list)
    up_to_date: list[str] = field(default_factory=list)
    # Pre-existing files/symlinks we won't overwrite - a genuine "conflict".
    skipped: list[str] = field(default_factory=list)
    # Filesystem failures during the global copy. Kept apart from ``skipped`` so a
    # write failure is never misreported as a "conflict", in the CLI summary and in
    # the nudge's telemetry reason. Only the copy path fills this.
    errored: list[str] = field(default_factory=list)
    # The distinct causes behind ``errored``. A set, not a per-entry list: the only
    # consumer asks whether the failed targets agreed on one cause, never which
    # target had which. Separate from the display strings above, which carry raw
    # OSError text that must not reach the browser.
    write_reasons: set[_InstallFailureReason] = field(default_factory=set)
    # Set when a project install was rerouted to a global copy, naming why. Surfaced
    # to telemetry so that cohort is countable - see InstallSkillsResponsePayload.
    fallback_reason: _FallbackReason | None = None


def _get_source_skills_dir() -> Path:
    """Get the path to bundled skills in the Streamlit package."""
    package_dir = Path(streamlit.__file__).parent
    return package_dir / ".agents" / "skills"


def _get_meta_skill_dir() -> Path:
    """Get the path to the bundled, version-agnostic meta-skill in the package.

    The meta-skill (a thin ``SKILL.md`` router plus ``scripts/discover.py``) is
    vendored in the wheel so global installs can copy it from local disk instead
    of downloading it from GitHub. ``discover.py`` finds the project's installed
    Streamlit at runtime and points the agent at the version-matched bundled
    content skills, so a single global install stays correct across Streamlit
    versions. It lives outside ``.agents/skills`` so project-mode discovery and
    skill detection never treat it as an installable content skill.
    """
    package_dir = Path(streamlit.__file__).parent
    return package_dir / ".agents" / "meta-skill"


def _discover_skills(source_dir: Path) -> list[str]:
    """Discover installable skills from the source directory.

    A valid skill is a directory containing SKILL.md.
    """
    if not source_dir.is_dir():
        return []

    return [
        entry.name
        for entry in sorted(source_dir.iterdir())
        if entry.is_dir() and (entry / "SKILL.md").is_file()
    ]


def _find_project_root(start: Path | None = None) -> Path:
    """Find the project root directory for installation.

    1. If the start dir or a non-home ancestor has .agents or .claude, use it
    2. Otherwise, walk up to find nearest .git
    3. Otherwise, fall back to the current working directory when it is an
       ancestor of (or equal to) the start dir — the common
       ``cd repo && streamlit run sub/app.py`` launch, where ``repo`` is the
       directory the developer thinks of as the project — and to the start dir
       otherwise (e.g. ``cd /tmp && streamlit run /proj/app.py``, where ``/tmp``
       must not become the install root). Never fall back to the home directory.

    Parameters
    ----------
    start
        Directory to begin the upward search from. Defaults to the current
        working directory. The in-app installer passes the running app's
        directory so the install lands in the same tree the nudge detection
        scans (``app_dir`` or its git root), rather than wherever the server
        happened to be launched from.
    """
    start_dir = start or Path.cwd()
    # Resolve home to handle symlinks/bind mounts reaching home via another path
    resolved_home = Path.home().resolve()

    def _is_home(path: Path) -> bool:
        """Check if path is the home directory, handling symlinks."""
        try:
            return path.resolve() == resolved_home
        except OSError:
            return False

    # Check if start_dir or a project ancestor already has agent directories.
    # Exclude the user's home directory so ~/.claude is not mistaken for
    # a project-local Claude configuration (including when start_dir == home).
    # Use is_dir() to ensure we only match directories, not files that happen
    # to be named .agents or .claude.
    for parent in [start_dir, *start_dir.parents]:
        if _is_home(parent):
            break
        if (parent / ".agents").is_dir() or (parent / ".claude").is_dir():
            return parent

    # Walk up to find git root, also excluding home directory to avoid
    # treating ~/.git as the project root (including when start_dir == home).
    for parent in [start_dir, *start_dir.parents]:
        if _is_home(parent):
            break
        git_path = parent / ".git"
        if git_path.exists():
            return parent

    # No marker found. Prefer the current working directory when it is an
    # ancestor of (or equal to) the start dir, so ``cd repo && streamlit run
    # sub/app.py`` installs into ``repo`` rather than the nested app-script dir.
    # Fall back to the start dir when cwd is unrelated, so a launch from an
    # arbitrary cwd never installs somewhere surprising. Never use home: a
    # project-local install belongs in the project, not ``~``.
    cwd = Path.cwd()
    try:
        cwd_resolved = cwd.resolve()
        start_resolved = start_dir.resolve()
    except OSError:  # pragma: no cover - defensive
        return start_dir
    if not _is_home(cwd) and (
        cwd_resolved == start_resolved or cwd_resolved in start_resolved.parents
    ):
        return cwd
    return start_dir


def _claude_cli_on_path() -> bool:
    """Whether a ``claude`` executable is reachable on the user's ``PATH``."""
    found = shutil.which("claude")
    if found is None:
        return False
    # Windows only: shutil.which() searches the current directory before PATH
    # there, so without this a checkout shipping claude.exe/.bat/.cmd would
    # decide where we write. Repo contents must not be an input to that.
    return not env_util.IS_WINDOWS or _lives_in_a_path_entry(found)


def _lives_in_a_path_entry(executable: str) -> bool:
    """Whether ``executable`` sits in a directory ``PATH`` actually names.

    A user who put "." on ``PATH`` themselves still counts - that is their
    choice, not the repo's.
    """
    found_dir = os.path.normcase(os.path.dirname(os.path.abspath(executable)))
    return found_dir in {
        os.path.normcase(os.path.abspath(entry))
        for entry in os.environ.get("PATH", "").split(os.pathsep)
        if entry
    }


# Broader than the "claude" row in _HARNESSES, which keys on ~/.claude alone for
# stable telemetry. Here a miss hides the skill from Claude Code, so we also
# accept ~/.claude.json and a `claude` on PATH. In practice the two only disagree
# for a CLI never invoked past `claude --version`: the first command that touches
# config writes both markers, before login (checked against Claude Code 2.1.235).
#
# Cached: the nudge display gate calls this on every script rerun, and
# shutil.which() walks all of PATH. A Claude Code install mid-session is missed
# until the server restarts; the next session sees a partial install and offers
# the repair.
@lru_cache(maxsize=1)
def _is_claude_code_present() -> bool:
    """Whether Claude Code appears to be installed on this machine.

    Claude Code reads only ``.claude/skills/``, never ``.agents/skills/``, so a
    missed detection hides the skill while a false positive costs unused
    symlinks. ``~/.claude`` is created lazily, so ``~/.claude.json`` or a
    ``claude`` on ``PATH`` also counts.
    """
    try:
        home = Path.home()
    except RuntimeError:
        # Path.home() raises when the home directory cannot be resolved. The
        # marker checks are impossible then, but the CLI can still be on PATH -
        # and a project-local .claude/skills/ install needs no home directory.
        pass
    else:
        if (home / ".claude").exists() or (home / ".claude.json").exists():
            return True

    return _claude_cli_on_path()


def _get_project_target_dirs(project_root: Path) -> list[Path]:
    """Get target directories for project skill installation.

    Always targets .agents/skills/. Also targets .claude/skills/
    when Claude Code appears to be installed.
    """
    targets = [project_root / ".agents" / "skills"]

    if _is_claude_code_present():
        targets.append(project_root / ".claude" / "skills")

    return targets


def _get_global_target_dirs() -> list[Path]:
    """Get target directories for global skill installation.

    Always targets ~/.agents/skills/. Also targets ~/.claude/skills/
    when Claude Code appears to be installed.
    """
    home = Path.home()
    targets = [home / ".agents" / "skills"]

    if _is_claude_code_present():
        targets.append(home / ".claude" / "skills")

    return targets


def _authoritative_global_target_dir() -> Path:
    """The global target whose write failure fails the whole install.

    - Claude Code detected -> ``~/.claude/skills``. That is what Claude Code
      reads; ``~/.agents/skills`` is best-effort.
    - No Claude Code -> ``~/.agents/skills``. No target has a verified reader,
      but leaving none authoritative would turn every write failure into silent
      success.

    Always one of :func:`_get_global_target_dirs`.
    """
    home = Path.home()
    if _is_claude_code_present():
        return home / ".claude" / "skills"
    return home / ".agents" / "skills"


# Completeness against the directories `streamlit skills` writes. The key state
# is ``partial``: the skill is in .agents/skills but not .claude/skills, so
# Claude Code cannot see it.
_InstallCompleteness = Literal[
    "absent",  # No target dir in either scope has the skill.
    "complete",  # Some scope has it in every target dir we could read.
    "partial",  # Some scope has it in some target dirs, and neither is complete.
    "unknown",  # There were target dirs, but not one of them could be read.
]


def _install_completeness(app_dir: str | None = None) -> _InstallCompleteness:
    """How completely the bundled skill is installed across target directories.

    Either scope (project or global) being complete is enough - a complete global
    install means every agent can load the skill, so a half-finished project
    install must not downgrade it.

    Best-effort - a permissions error never reports a working install as
    partial:

    - Target dirs that cannot be resolved are skipped.
    - Target dirs that cannot be read count as unknown, not missing.
    - When no target dir in any scope can be read, the whole answer is
      ``unknown``: "we could not look" is not evidence the skill is missing, and
      marker detection cannot see through those dirs either.

    Deliberately uncached, so repairing a partial install takes effect at once.

    Parameters
    ----------
    app_dir
        Directory of the running app's main script, used to resolve the project
        root exactly as an install triggered from that app would. ``None`` falls
        back to the current working directory.
    """
    project_dirs: list[Path] = []
    global_dirs: list[Path] = []
    try:
        project_root = _find_project_root(Path(app_dir) if app_dir else None)
    except (OSError, RuntimeError):
        # RuntimeError can be raised by Path.home() when the home directory
        # cannot be determined. This is a best-effort check, so skip project dirs.
        pass
    else:
        try:
            project_dirs.extend(_get_project_target_dirs(project_root))
        except (OSError, RuntimeError):
            # Same reasoning as above; still check global dirs.
            pass

    try:
        global_dirs.extend(_get_global_target_dirs())
    except (OSError, RuntimeError):
        # Keep any project dirs already collected above instead of discarding
        # them; still a best-effort check, so just skip the global dirs.
        pass

    partial = False
    read_a_target = False
    # Project scope first, but either scope being complete returns immediately,
    # so the order does not affect the result.
    scopes = [scope_dirs for scope_dirs in (project_dirs, global_dirs) if scope_dirs]
    for scope_dirs in scopes:
        # Directories we could not read are dropped rather than treated as
        # missing: an unreadable path means "unknown", and reporting the skill
        # as uninstalled because of a permissions error would pester users who
        # are in fact set up correctly.
        known = [
            present
            for present in (_skill_present_in(target_dir) for target_dir in scope_dirs)
            if present is not None
        ]
        if not known:
            # Not one target in this scope answered, so it is evidence of
            # nothing - neither an install nor a missing one.
            continue
        read_a_target = True
        if all(known):
            return "complete"
        if any(known):
            partial = True

    if partial:
        return "partial"
    if scopes and not read_a_target:
        # Targets existed but none could be read. "Absent" here would blame a
        # permissions error for a missing install. (No targets at all stays
        # "absent": an install can still succeed once the lookup recovers.)
        return "unknown"
    return "absent"


def are_skills_installed() -> bool:
    """Whether the startup recommendation should stay quiet about missing skills.

    True for ``complete`` and ``unknown``. A partial install returns False, so
    the startup recommendation prints again and the re-run fills in the missing
    target. ``unknown`` (every target unreadable) returns True because the
    recommendation has no dismissal path and the install it points at would hit
    the same error.

    Best-effort: it does not validate skill contents.
    """
    return _install_completeness() in {"complete", "unknown"}


def should_recommend_skills_in_console() -> bool:
    """Whether console output should recommend installing the skills.

    Unlike the in-app nudge, this covers headless mode too: coding agents start
    apps headless to skip the browser, and they read the console. It returns
    False:

    - In browser hosts such as stlite.
    - In headless mode on Linux or BSD, where deployed apps run (Community
      Cloud, Docker, Snowflake).
    - When the welcome message is hidden.
    - Once the skills are installed, or when none of their install locations
      can be read.
    """
    from streamlit import config

    if env_util.IS_EMSCRIPTEN:
        # Pyodide has no terminal to run ``streamlit skills`` in.
        return False
    if env_util.IS_LINUX_OR_BSD and config.get_option("server.headless"):
        return False
    if config.get_option("logger.hideWelcomeMessage"):
        return False
    return not are_skills_installed()


def _skill_present_in(target_dir: Path) -> bool | None:
    """Whether the bundled skill path exists in ``target_dir``.

    Returns ``None`` when the filesystem cannot determine this, so callers can
    tell "not there" apart from "could not look". Dangling symlinks count as
    present.
    """
    skill_path = target_dir / _GLOBAL_SKILL_NAME
    try:
        # lstat() instead of exists()/is_symlink(): those swallow OSError and
        # collapse "could not look" into "missing". lstat() raises on permission
        # errors and does not follow symlinks.
        skill_path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        # Nothing there, or a parent component is a file - either way the skill
        # is genuinely absent rather than unreadable.
        return False
    except OSError:
        # Permissions, a dead mount, a path over the OS length limit: we could
        # not look, which is not the same as "not installed".
        return None
    return True


def _is_streamlit_owned_symlink(link_path: Path, bundled_skill_names: set[str]) -> bool:
    """Check if a symlink appears to be a Streamlit-managed skill link.

    Returns True for any symlink whose name matches a bundled skill, since
    these names are specific enough that users are unlikely to create their own.
    """
    return link_path.is_symlink() and link_path.name in bundled_skill_names


def _relative_skill_paths(root: Path) -> list[tuple[str, str]]:
    """Return relative paths and path types for a copied skill directory."""
    paths = [
        (
            path.relative_to(root).as_posix(),
            "dir" if path.is_dir() and not path.is_symlink() else "file",
        )
        for path in root.rglob("*")
    ]
    return sorted(paths)


def _skill_copy_matches(source_path: Path, target_path: Path) -> bool:
    """Check whether a managed copied skill matches the source skill."""
    if not target_path.is_dir():
        return False

    if _relative_skill_paths(source_path) != _relative_skill_paths(target_path):
        return False

    for source_file in source_path.rglob("*"):
        rel_path = source_file.relative_to(source_path)
        if source_file.is_dir() and not source_file.is_symlink():
            continue
        if (target_path / rel_path).read_bytes() != source_file.read_bytes():
            return False

    return True


@lru_cache(maxsize=8)
def _symlink_blocker(project_root: Path, source_path: Path) -> _FallbackReason | None:
    """Return why project install can't use symlinks here, or ``None`` if it can.

    Probes by actually creating one in a temp dir, then classifies the failure rather
    than collapsing it to "unsupported" - most Windows users land here and then
    *succeed* via the global fallback, so this is what their success label carries,
    and only ``symlinks_no_privilege`` (Developer Mode off) is a cause a user can fix.
    """
    # Cached: the probe WRITES (a temp dir plus a symlink) into project_root, and
    # the nudge display gate calls this on every script rerun - uncached, a passive
    # eligibility check would churn the user's project directory continuously.
    # Symlink support is a property of the OS and filesystem rather than of a
    # moment in time (enabling Windows Developer Mode needs a restart anyway), so
    # a process-lifetime answer is accurate.
    try:
        with tempfile.TemporaryDirectory(
            prefix=".streamlit-skills-", dir=project_root
        ) as temp_dir:
            link_path = Path(temp_dir) / "skill-link"
            link_path.symlink_to(source_path, target_is_directory=True)
            if link_path.is_symlink():
                return None
            # Created without error yet isn't a symlink: treat as unsupported rather
            # than claiming success we can't verify.
            return "symlinks_unsupported"
    except NotImplementedError:
        return "symlinks_unsupported"
    except OSError as e:
        # ERROR_PRIVILEGE_NOT_HELD: the account lacks SeCreateSymbolicLinkPrivilege,
        # which in practice means Windows Developer Mode is off. Distinguishing this
        # is the point of the exercise - it is the one cause a user can simply fix.
        if getattr(e, "winerror", None) == 1314:
            return "symlinks_no_privilege"
        # ``errno`` is Optional on OSError, and dict.get is typed to reject None, so
        # the guard is for the type checker rather than for runtime behaviour.
        if (
            e.errno is not None
            and _WRITE_REASON_BY_ERRNO.get(e.errno) == "write_denied"
        ):
            return "symlinks_denied"
        return "symlinks_unsupported"


def _get_display_path(
    target_path: Path, base_path: Path, use_tilde: bool = False
) -> Path:
    """Get a user-friendly display path, relative to base if possible."""
    try:
        rel_path = target_path.relative_to(base_path)
        return Path("~") / rel_path if use_tilde else rel_path
    except ValueError:
        return target_path


def _symlink_target_would_conflict(target_path: Path) -> bool:
    """Return whether a real (non-symlink) file or directory occupies the target,
    blocking a project (symlink) install.
    """
    # Shared by _install_skill_symlink (which skips such a target) and the nudge
    # display gate (_one_click_install_would_be_refused) so the two cannot drift.
    # Symlinks are excluded because the installer replaces any symlink named
    # after a bundled skill; a broken one has exists() == False regardless.
    return target_path.exists() and not target_path.is_symlink()


def _copy_target_would_conflict(target_path: Path) -> bool:
    """Return whether a real (non-symlink) file occupies the target, blocking a
    global (copy) install.
    """
    # The copy counterpart to _symlink_target_would_conflict, and deliberately
    # narrower: the copy install replaces a real directory (staging to a temp dir
    # first) and unlinks a name-owned symlink, so only a real file blocks it.
    # Shared by _install_skill_copy and the nudge display gate, same as above.
    return (
        target_path.exists()
        and not target_path.is_symlink()
        and not target_path.is_dir()
    )


def _install_skill_symlink(
    skill_name: str,
    source_dir: Path,
    target_dir: Path,
    result: _InstallResult,
    bundled_skill_names: set[str],
) -> bool:
    """Install a single skill as a symlink to the source directory.

    Returns True if symlink was created successfully, False if symlinks
    are not supported (for fallback handling).
    """
    source_path = source_dir / skill_name
    target_path = target_dir / skill_name
    rel_target_path = _get_display_path(target_path, Path.cwd())

    # Pre-symlink filesystem work runs under one guard: any OSError here means we
    # can't lay the symlink, so return False and let the caller fall back to a global
    # copy rather than letting it escape and be misbooked as a hard write failure.
    try:
        # Ensure parent directory exists
        target_dir.mkdir(parents=True, exist_ok=True)

        # A real (non-symlink) file or directory is a hard conflict - skip it.
        if _symlink_target_would_conflict(target_path):
            result.skipped.append(f"{rel_target_path} (existing file or directory)")
            return True

        # A symlink (valid or broken) at the target - replace it if it's ours.
        if target_path.is_symlink():
            try:
                resolved = target_path.resolve()
                if resolved == source_path.resolve():
                    result.up_to_date.append(str(rel_target_path))
                    return True
            except (OSError, ValueError):
                # Broken symlink or resolution error - check ownership pattern below
                pass

            # Check if it's a Streamlit-owned symlink we can replace
            if _is_streamlit_owned_symlink(target_path, bundled_skill_names):
                target_path.unlink()
            else:
                result.skipped.append(f"{rel_target_path} (existing symlink)")
                return True
    except (OSError, NotImplementedError):
        return False

    # Compute the relative symlink target from the REAL (symlink-resolved) paths
    # of both ends. os.path.relpath counts ``..`` levels against the logical
    # path, but the kernel resolves the resulting relative link against the
    # link's *physical* location — so a logical path with a depth-changing
    # symlinked ancestor (macOS /var -> /private/var, container bind-mounts, a
    # symlinked /home) yields a link that dangles. Resolving both sides first
    # makes the ``..`` count match the physical layout, so the link always
    # resolves and the nudge's skill detection can follow it.
    try:
        rel_source = os.path.relpath(
            os.path.realpath(source_path), os.path.realpath(target_path.parent)
        )
    except (ValueError, OSError):
        # Cross-drive on Windows (ValueError) or a resolution error - use the
        # absolute (resolved) source path, which still resolves correctly.
        rel_source = os.path.realpath(source_path)

    # Create symlink
    try:
        target_path.symlink_to(rel_source, target_is_directory=True)
        result.installed.append(str(rel_target_path))
        return True
    except (OSError, NotImplementedError):
        # Symlink not supported (e.g., Windows without Developer Mode, or some
        # environments where symlinks are not implemented)
        return False


def _install_skill_copy(
    skill_name: str,
    source_dir: Path,
    target_dir: Path,
    result: _InstallResult,
    bundled_skill_names: set[str],
) -> None:
    """Install a single skill by copying files to target directory."""
    source_path = source_dir / skill_name
    target_path = target_dir / skill_name
    rel_target_path = _get_display_path(target_path, Path.home(), use_tilde=True)

    # All filesystem work runs under one try so a failure at ANY step is recorded as
    # a write failure classified by errno, instead of escaping as an uncaught OSError
    # the caller can only classify as "unknown".
    try:
        # Ensure parent directory exists
        target_dir.mkdir(parents=True, exist_ok=True)

        old_target_to_remove: Path | None = None

        # A real (non-symlink) file is a hard conflict - skip it. Routed through the
        # shared predicate so the nudge display gate's preflight cannot drift from what
        # this actually skips.
        if _copy_target_would_conflict(target_path):
            result.skipped.append(f"{rel_target_path} (existing file)")
            return

        if target_path.is_symlink():
            if _is_streamlit_owned_symlink(target_path, bundled_skill_names):
                target_path.unlink()
            else:
                result.skipped.append(f"{rel_target_path} (existing symlink)")
                return
        elif target_path.is_dir():
            if _skill_copy_matches(source_path, target_path):
                result.up_to_date.append(str(rel_target_path))
                return
            old_target_to_remove = target_path

        # Copy to a temp location and swap, so a failed copy leaves the working
        # installation in place.
        if old_target_to_remove is not None:
            temp_path = target_path.with_name(f".{skill_name}.tmp")
            if temp_path.exists():
                shutil.rmtree(temp_path)
            shutil.copytree(source_path, temp_path)
            # Now safe to remove old and rename new
            shutil.rmtree(old_target_to_remove)
            temp_path.rename(target_path)
        else:
            shutil.copytree(source_path, target_path)
        result.installed.append(str(rel_target_path))
    except OSError as e:
        # Clean up temp path only if target still exists (meaning old wasn't removed).
        # If target is gone, the old directory was deleted and temp is our only copy -
        # keep it so the user isn't left with nothing.
        temp_path = target_path.with_name(f".{skill_name}.tmp")
        if temp_path.exists() and target_path.exists():
            shutil.rmtree(temp_path, ignore_errors=True)
        # A write failure, not a conflict - record it in ``errored`` so it is
        # classified as such, not "conflict", and note the errno-derived cause so the
        # telemetry reason names which write failed.
        result.errored.append(f"{rel_target_path} (copy failed: {e})")
        result.write_reasons.add(classify_write_error(e))


def _safe_echo(
    message: str = "",
    *,
    fg: str | None = None,
    bold: bool | None = None,
    nl: bool = True,
) -> None:
    """Print a line of install output without ever raising.

    Prints characters stdout cannot encode as ``?`` and drops the line on any
    other write error.
    """
    # Never let printing fail the install: the output only describes it. The
    # one-click install prints to the server's stdout, which can refuse text:
    # - a Windows pipe (an IDE run panel, or an agent that launched
    #   `streamlit run`) uses the ANSI code page, which has no ✓/⚠/→
    # - a launcher that exited leaves a broken pipe
    # - an app that redirects stdout into an element raises NoSessionContext,
    #   since the install runs outside the script thread
    # Plain lines skip click.style so they get no trailing reset code, as with
    # click.echo.
    styled = fg is not None or bold is not None
    text = click.style(message, fg=fg, bold=bold) if styled else message
    try:
        try:
            click.echo(text, nl=nl)
        except UnicodeEncodeError:
            # Click writes through sys.stdout (except on a Windows console), so
            # re-encode in its codec. Not the error's own encoding: cp1252
            # reports the generic "charmap" codec (Latin-1), which would also
            # replace cp1252-only characters such as € or —.
            encoding = getattr(sys.stdout, "encoding", None) or "ascii"
            click.echo(text.encode(encoding, "replace").decode(encoding), nl=nl)
    except Exception as ex:
        _LOGGER.debug("Could not print skills install output", exc_info=ex)


def _print_result(result: _InstallResult) -> None:
    """Print the installation result summary."""
    if result.installed:
        _safe_echo("\n✓ Installed:", fg="green", bold=True)
        for path in result.installed:
            _safe_echo(
                f"  {click.style('→', fg='green')} {click.style(path, fg='cyan')}"
            )

    if result.up_to_date:
        _safe_echo("\n● Up to date:", fg="blue", bold=True)
        for path in result.up_to_date:
            _safe_echo(
                f"  {click.style('→', fg='blue')} {click.style(path, fg='cyan')}"
            )

    if result.skipped:
        _safe_echo("\n⚠ Skipped due to conflicts:", fg="yellow", bold=True)
        for path in result.skipped:
            _safe_echo(f"  {click.style('→', fg='yellow')} {path}")

    if result.errored:
        _safe_echo("\n✗ Failed to write:", fg="red", bold=True)
        for path in result.errored:
            _safe_echo(f"  {click.style('→', fg='red')} {path}")


def _prompt_install_mode() -> str:
    """Prompt user to select install mode."""
    _safe_echo()
    _safe_echo(
        "Install skills to enable agents to build better Streamlit apps",
        fg="magenta",
        bold=True,
    )
    _safe_echo()
    _safe_echo("Install mode:")
    _safe_echo(
        f"  {click.style('[p]', fg='cyan', bold=True)} "
        f"Project {click.style('(recommended)', fg='green')} - "
        "skills available in this project only"
    )
    _safe_echo(
        f"  {click.style('[g]', fg='cyan', bold=True)} "
        f"Global - "
        "skills available across all projects"
    )
    _safe_echo()

    while True:
        choice = click.prompt("Choice", default="p", show_default=True).strip().lower()
        if choice in {"", "p", "project"}:
            return "project"
        if choice in {"g", "global"}:
            return "global"
        _safe_echo("Invalid choice. Enter 'p' for project or 'g' for global install.")


def _confirm_project_installation(
    project_root: Path,
    skills: list[str],
    target_dirs: list[Path],
) -> bool:
    """Show project installation plan and confirm with user."""
    _safe_echo()
    _safe_echo(
        f"Installing to project: {click.style(str(project_root), fg='bright_blue')}"
    )

    _safe_echo("\nSkills to install:", bold=True)
    for skill in skills:
        _safe_echo(
            f"  {click.style('•', fg='magenta')} {click.style(skill, fg='cyan')}"
        )

    _safe_echo("\nTarget directories:", bold=True)
    for target_dir in target_dirs:
        try:
            rel_path = target_dir.relative_to(project_root)
        except ValueError:
            rel_path = target_dir
        _safe_echo(
            f"  {click.style('•', fg='magenta')} "
            f"{click.style(str(rel_path) + '/', fg='cyan')}"
        )

    _safe_echo()
    return click.confirm("Proceed with installation?", default=True)


def _confirm_global_installation(target_dirs: list[Path]) -> bool:
    """Show global installation plan and confirm with user."""
    _safe_echo()
    _safe_echo("Installing globally")

    _safe_echo("\nSource:", bold=True)
    _safe_echo(
        f"  {click.style('•', fg='magenta')} "
        f"{click.style(str(_get_meta_skill_dir() / _GLOBAL_SKILL_NAME), fg='cyan')}"
    )

    _safe_echo("\nSkill to install:", bold=True)
    _safe_echo(
        f"  {click.style('•', fg='magenta')} "
        f"{click.style(_GLOBAL_SKILL_NAME, fg='cyan')}"
    )

    _safe_echo("\nTarget directories:", bold=True)
    home = Path.home()
    for target_dir in target_dirs:
        try:
            rel_path = Path("~") / target_dir.relative_to(home)
        except ValueError:
            rel_path = target_dir
        _safe_echo(
            f"  {click.style('•', fg='magenta')} "
            f"{click.style(str(rel_path) + '/', fg='cyan')}"
        )

    _safe_echo()
    return click.confirm("Proceed with installation?", default=True)


def _concise_install_paths(entries: list[str]) -> list[str]:
    """Collapse ``_InstallResult`` entries to short paths safe to show a user.

    Entries look like ``"<path> (why)"``. Both failure messages built from them are
    shown verbatim in the in-app nudge, so keep only the ``<harness>/skills/<skill>``
    tail and drop the parenthetical: neither an absolute server path nor a raw
    ``OSError`` string may reach the browser.
    """
    paths = []
    for entry in entries:
        # Split from the RIGHT: the reason is always the last parenthetical, but a
        # path component may legitimately contain " (" (e.g. "~/My App (old)/").
        # Splitting from the left would truncate the path there, defeating the
        # last-three-parts collapse below and leaking the leading directories —
        # which on a real machine means the user's home dir and username.
        raw = entry.rsplit(" (", 1)[0]
        parts = Path(raw).parts
        paths.append(Path(*parts[-3:]).as_posix() if len(parts) >= 3 else raw)
    return paths


def _conflict_error(skipped: list[str]) -> InstallError:
    """Build a specific "couldn't install" error that names the conflicting
    paths, rather than a vague "remove conflicting files".

    ``skipped`` entries are formatted ``"<path> (<reason>)"``. We surface the
    paths so the user knows exactly what to remove, collapsed to the concise
    ``<harness>/skills/<skill>`` tail (like the install summary) so the message
    never leaks an absolute path when the server's cwd isn't the project root.
    This message is what the in-app nudge shows verbatim on failure, so it must
    stand on its own (the CLI's detailed ``_print_result`` output never reaches
    the browser).
    """
    paths = _concise_install_paths(skipped)
    joined = ", ".join(paths)
    plural = len(paths) != 1
    return InstallError(
        f"{joined} already exist{'' if plural else 's'}. "
        f"Remove {'them' if plural else 'it'} and try again.",
        reason="conflict",
    )


def _write_error(
    result: _InstallResult,
    reasons: set[_InstallFailureReason] | None = None,
) -> InstallError:
    """Build a write-failure error for the copy install path.

    Distinct from :func:`_conflict_error` (pre-existing files).

    ``reasons`` restricts which causes set the telemetry reason - in practice,
    those from the authoritative target. ``None`` uses every recorded cause. A
    best-effort target's failure still appears in the user-facing message, but it
    must not pick the telemetry reason: the dir a harness actually reads decides
    the label.

    - All causes agree -> that cause.
    - They disagree, or none was recorded -> ``write_failed``, since labelling a
      half-permissions, half-disk-full set "permission denied" would point
      whoever reads the telemetry at the wrong fix.
    """
    joined = ", ".join(_concise_install_paths(result.errored))
    justifying = result.write_reasons if reasons is None else reasons
    reason: _InstallFailureReason = (
        next(iter(justifying)) if len(justifying) == 1 else "write_failed"
    )
    return InstallError(
        f"Could not write {joined}. Check folder permissions and free disk "
        "space, then try again.",
        reason=reason,
    )


def _install_project_skills(
    *,
    yes: bool = False,
    fallback_to_global: bool = True,
    app_dir: str | None = None,
) -> _InstallResult:
    """Install bundled skills to the current project via symlinks."""
    # Discover bundled skills
    source_skills_dir = _get_source_skills_dir()
    if not source_skills_dir.is_dir():
        # Keep the absolute path in the server log only - this message is shown
        # verbatim in the in-app nudge, so it must not leak a server path.
        _LOGGER.warning("Bundled skills directory not found at %s", source_skills_dir)
        raise InstallError(
            "Bundled skills were not found in your Streamlit installation. "
            "Reinstall Streamlit and try again.",
            reason="source_missing",
        )

    skills = _discover_skills(source_skills_dir)
    if not skills:
        raise InstallError(
            "No installable skills found in Streamlit package.", reason="no_skills"
        )

    # Determine targets. The in-app installer passes ``app_dir`` so the project
    # root resolves from the running app's directory (matching the nudge's skill
    # detection), instead of the server's working directory.
    project_root = _find_project_root(Path(app_dir) if app_dir else None)
    target_dirs = _get_project_target_dirs(project_root)

    symlink_blocker = _symlink_blocker(project_root, source_skills_dir / skills[0])
    if symlink_blocker is not None:
        if fallback_to_global:
            _safe_echo(
                "\n⚠ Symlinks not supported on this system.",
                fg="yellow",
                bold=True,
            )
            _safe_echo(
                "Project install uses symlinks so skills stay matched to your "
                "active Streamlit environment."
            )
            _safe_echo(
                "Falling back to global installation. On Windows, enable "
                "Developer Mode to use project installs."
            )
            _safe_echo()
            global_result = _install_global_skills(yes=yes)
            global_result.fallback_reason = symlink_blocker
            return global_result

        raise InstallError(
            "Symlinks not supported. Use --global for global installation.",
            reason="symlinks_unsupported",
        )

    # Confirm installation
    if not yes and not _confirm_project_installation(project_root, skills, target_dirs):
        _safe_echo("Installation cancelled.")
        raise click.Abort()

    # Install skills
    result = _InstallResult()
    symlink_failed = False
    bundled_skill_names = set(skills)

    for skill_name in skills:
        for target_dir in target_dirs:
            success = _install_skill_symlink(
                skill_name, source_skills_dir, target_dir, result, bundled_skill_names
            )
            if not success:
                symlink_failed = True
                break
        if symlink_failed:
            break

    # Handle symlink failure (Windows without Developer Mode)
    if symlink_failed and fallback_to_global:
        # Don't clean up partial project symlinks - they're in a different location
        # than global install (~/.agents vs project/.agents) and serve as fallback
        # if global install fails.
        _safe_echo(
            "\n⚠ Symlinks not supported on this system.",
            fg="yellow",
            bold=True,
        )
        _safe_echo("Falling back to global installation mode...")
        _safe_echo()
        try:
            global_result = _install_global_skills(yes=yes)
            # The pre-check said symlinks work here, yet laying one still failed -
            # distinct from the categorical case above, and worth chasing separately.
            global_result.fallback_reason = "symlink_failed"
            return global_result
        except click.ClickException:
            # Global install failed - partial project symlinks remain as fallback
            raise
        except click.exceptions.Abort:
            # User cancelled global install - report that nothing was fully installed
            raise InstallError(
                "Installation incomplete. Project symlinks failed and global install "
                "was cancelled.",
                reason="incomplete",
            )

    if symlink_failed:
        raise InstallError(
            "Symlinks not supported. Use --global for global installation.",
            reason="symlinks_unsupported",
        )

    # Report results
    _print_result(result)

    if result.installed or result.up_to_date:
        _safe_echo()
        _safe_echo("✨ Successfully installed to ", fg="green", bold=True, nl=False)
        _safe_echo(str(project_root), fg="bright_blue")
        if result.installed:
            _safe_echo()
            _safe_echo("Note: ", fg="bright_black", bold=True, nl=False)
            _safe_echo(
                "Installed skills are symlinks to your local Streamlit environment.",
                fg="bright_black",
            )
            _safe_echo(
                "      They generally should not be committed to git.",
                fg="bright_black",
            )
        _safe_echo()
        _safe_echo("Recommended .gitignore snippet:", fg="bright_black", bold=True)
        gitignore_snippet = _generate_gitignore_snippet(
            skills, target_dirs, project_root
        )
        for line in gitignore_snippet.splitlines():
            _safe_echo(f"  {line}", fg="bright_black")
    elif result.skipped:
        raise _conflict_error(result.skipped)

    return result


def _install_global_skills(*, yes: bool = False) -> _InstallResult:
    """Install the version-agnostic meta-skill globally from the local package.

    The meta-skill is vendored inside the installed ``streamlit`` package
    (:func:`_get_meta_skill_dir`), so we copy it from local disk with no network
    dependency. The old implementation downloaded it from GitHub, which made the
    in-app one-click install fail for ~1 in 8 Windows users on locked-down
    networks (see issue #15933) and raised a security review of runtime external
    downloads. Copying the bundled meta-skill removes both problems; its
    ``discover.py`` still resolves the version-matched content skills at runtime,
    so a single global install stays correct across Streamlit versions.
    """
    target_dirs = _get_global_target_dirs()

    # Confirm installation
    if not yes and not _confirm_global_installation(target_dirs):
        _safe_echo("Installation cancelled.")
        raise click.Abort()

    # The meta-skill ships in the wheel; copy it from local disk (no network).
    meta_skill_dir = _get_meta_skill_dir()
    meta_skill = meta_skill_dir / _GLOBAL_SKILL_NAME
    # The meta-skill is a router (SKILL.md) plus the discover.py it points the
    # agent at; SKILL.md alone is inert. Require BOTH so a stripped wheel or a
    # too-narrow package-data glob surfaces as an error instead of a "successful"
    # install of a skill that fails the moment an agent runs discover.py.
    if not (
        (meta_skill / "SKILL.md").is_file()
        and (meta_skill / "scripts" / "discover.py").is_file()
    ):
        # Keep the absolute path in the server log only - this message is shown
        # verbatim in the in-app nudge, so it must not leak a server path.
        _LOGGER.warning(
            "Bundled meta-skill %r is incomplete under %s "
            "(need SKILL.md + scripts/discover.py)",
            _GLOBAL_SKILL_NAME,
            meta_skill_dir,
        )
        raise InstallError(
            f"The bundled '{_GLOBAL_SKILL_NAME}' meta-skill was not found in your "
            "Streamlit installation. Reinstall Streamlit and try again.",
            # Distinct from source_missing: the directory is there but a required
            # file is not, which points at a too-narrow package-data glob rather
            # than skills being absent from the wheel entirely.
            reason="source_incomplete",
        )

    # Per-target results let us judge each target's outcome. The merged
    # _InstallResult cannot: write_reasons is a set, so identical failures on
    # different targets are indistinguishable.
    result = _InstallResult()
    # For global install, only one skill is installed but we use a set for consistency
    bundled_skill_names = {_GLOBAL_SKILL_NAME}
    authoritative_dir = _authoritative_global_target_dir()
    authoritative_failed = False
    authoritative_reasons: set[_InstallFailureReason] = set()
    degraded_dirs: list[Path] = []

    for target_dir in target_dirs:
        target_result = _InstallResult()
        _install_skill_copy(
            _GLOBAL_SKILL_NAME,
            meta_skill_dir,
            target_dir,
            target_result,
            bundled_skill_names,
        )
        if target_result.errored:
            if target_dir == authoritative_dir:
                authoritative_failed = True
                authoritative_reasons |= target_result.write_reasons
            else:
                degraded_dirs.append(target_dir)
        result.installed += target_result.installed
        result.up_to_date += target_result.up_to_date
        result.skipped += target_result.skipped
        result.errored += target_result.errored
        result.write_reasons |= target_result.write_reasons

    # Report results
    _print_result(result)

    # Fail only when the authoritative target failed: a detected harness reads
    # that path, so the install reached no agent. A best-effort miss is not a
    # failure - it avoids nudging a developer whose Claude Code works into a
    # repair loop on an unwritable extra dir.
    if authoritative_failed:
        raise _write_error(result, authoritative_reasons)

    # Backstop: nothing landed anywhere. Currently unreachable because the
    # authoritative dir is always in target_dirs, but prevents a future extra
    # target from turning a total failure into silent success.
    if result.errored and not (result.installed or result.up_to_date):
        raise _write_error(result)

    if degraded_dirs:
        # Not swallowed. _print_result above already lists it under "Failed to
        # write" for a CLI user; this leaves the same trace in the server log for
        # the in-app install, which has no terminal to print to.
        _LOGGER.warning(
            "Skills install wrote %s but could not write best-effort target(s) %s. "
            "Reporting success: the skill is installed where a detected agent "
            "reads it.",
            authoritative_dir,
            ", ".join(str(path) for path in degraded_dirs),
        )

    if result.installed or result.up_to_date:
        _safe_echo()
        _safe_echo(
            "✨ Successfully installed globally",
            fg="green",
            bold=True,
        )
        if result.installed:
            _safe_echo()
            _safe_echo("Note: ", fg="bright_black", bold=True, nl=False)
            _safe_echo(
                "Global skills include a discover.py script that finds",
                fg="bright_black",
            )
            _safe_echo(
                "      project-specific bundled skills at runtime.",
                fg="bright_black",
            )
    elif result.skipped:
        raise _conflict_error(result.skipped)

    return result


def install_skills(
    *, global_mode: bool = False, yes: bool = False, app_dir: str | None = None
) -> _InstallResult:
    """Install Streamlit AI-agent skills.

    Parameters
    ----------
    global_mode
        If True, install globally to home directories.
        If False (default), install to project directories via symlinks.
    yes
        If True, skip all confirmation prompts.
    app_dir
        Directory of the running app's main script. When provided (the in-app
        one-click install), the project-mode install resolves its root from this
        directory so it lands in the same tree the nudge's skill detection scans.
        Defaults to ``None`` (CLI use), which resolves from the current working
        directory.

    Returns
    -------
    _InstallResult
        The skills that were newly installed, already up to date, or skipped.
    """
    # Check if running interactively
    if not yes and not sys.stdin.isatty():
        raise InstallError(
            "Non-interactive terminal detected. Use --yes to skip prompts.",
            reason="non_interactive",
        )

    # Interactive mode selection (when not using flags)
    if not yes and not global_mode:
        mode = _prompt_install_mode()
        if mode == "global":
            global_mode = True

    if global_mode:
        return _install_global_skills(yes=yes)
    return _install_project_skills(yes=yes, app_dir=app_dir)


def _install_location(path: str) -> str:
    """Return a concise ``<harness>/skills`` label for an installed skill path.

    Install display paths are relative to the current working directory when
    possible (e.g. ``.agents/skills/<skill>``), but fall back to an absolute
    path when the resolved project root is an ancestor of the cwd (e.g. running
    ``streamlit run sub/app.py`` from a subdirectory). Global installs use a
    home-relative ``~/.agents/skills/<skill>`` form. The skill target layout is
    always ``<harness>/skills/<skill>``, so collapse to the final two segments
    of the parent directory to keep the in-app summary concise — but preserve a
    leading ``~`` so a global (home) install is not mislabeled as project-local.
    """
    parent = Path(path).parent
    parts = parent.parts
    if parts and parts[0] == "~":
        # Home-relative global install: keep the ``~`` so the message reads
        # e.g. "~/.agents/skills" rather than being collapsed to
        # ".agents/skills" (which looks project-local).
        return parent.as_posix()
    if len(parts) > 2:
        return Path(*parts[-2:]).as_posix()
    return parent.as_posix()


def summarize_install(result: _InstallResult) -> str:
    """Return a short, user-facing summary of an install for the in-app nudge.

    Reports where skills were newly installed, or that they were already up to
    date, and flags any skills skipped due to conflicts so a partial install is
    not silently presented as a complete success. Used to give the one-click
    "install skills" toast concrete feedback instead of a generic confirmation.
    Returns an empty string when there is nothing meaningful to report.
    """
    parts: list[str] = []
    if result.installed:
        # Collapse the per-skill target paths to their distinct parent dirs
        # (e.g. ".agents/skills", ".claude/skills") for a concise message.
        locations = sorted({_install_location(path) for path in result.installed})
        # Terminate with a period so a following "N skipped" sentence reads as
        # two sentences ("Installed to .agents/skills. 1 skill skipped…") rather
        # than running together.
        parts.append("Installed to " + ", ".join(locations) + ".")
    elif result.up_to_date:
        parts.append("Skills are already up to date.")
    if result.skipped:
        # Surface skipped skills so a mixed result (some installed/up-to-date,
        # some skipped due to a conflicting file) is not mistaken for "all done".
        count = len(result.skipped)
        noun = "skill" if count == 1 else "skills"
        parts.append(f"{count} {noun} skipped due to conflicts.")
    return " ".join(parts)


def _nudge_dismissed_marker_path() -> Path:
    """Return the path to the marker file that suppresses the skills nudge."""
    from streamlit import file_util

    return Path(file_util.get_streamlit_file_path(".skills_nudge_dismissed"))


def write_nudge_dismissed_marker() -> None:
    """Persist the user's "don't ask again" choice for the skills nudge.

    Creates an empty marker file under the user's Streamlit config directory,
    creating parent directories as needed. ``should_show_skills_nudge`` checks
    for this file, so once written the in-app nudge is no longer shown.
    """
    marker = _nudge_dismissed_marker_path()
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch(exist_ok=True)


_STREAMLIT_SKILL_NAMES: Final = (
    "developing-with-streamlit",
    "developing-with-streamlit-in-snowflake",
)
_SKILL_MARKER_FILENAME: Final = "SKILL.md"
# (harness, project_skills_dir, home_skills_dir, agent_home_dir) - skill dirs
# are checked for the SKILL.md marker; agent_home_dir is checked for existence
# to detect the harness itself independent of Streamlit skills.
_HARNESSES: Final = (
    ("agents", ".agents/skills", ".agents/skills", ".agents"),
    ("claude", ".claude/skills", ".claude/skills", ".claude"),
    ("codex", ".codex/skills", ".codex/skills", ".codex"),
    ("copilot", ".github/skills", ".copilot/skills", ".copilot"),
    ("cortex", ".cortex/skills", ".snowflake/cortex/skills", ".snowflake/cortex"),
    ("cursor", ".cursor/skills", ".cursor/skills", ".cursor"),
    # Devin Desktop (formerly Windsurf) still creates ~/.codeium/windsurf, but
    # reads global skills from ~/.config/devin/skills.
    ("devin", ".devin/skills", ".config/devin/skills", ".codeium/windsurf"),
    ("gemini", ".gemini/skills", ".gemini/skills", ".gemini"),
    ("opencode", ".opencode/skills", ".config/opencode/skills", ".config/opencode"),
)


# Max directory levels to walk when searching for a ``.git`` ancestor. Bounded
# to avoid scanning the entire filesystem on pathological layouts.
_MAX_REPO_ROOT_WALK_DEPTH: Final = 20


def _find_git_root(start: str) -> str | None:
    """Return the nearest ancestor of ``start`` containing a ``.git`` entry, or ``None``.

    Uses a bounded stdlib ancestor walk instead of Git or a Git library. Hosted-app
    startup hits this via ``create_page_profile_message``, and the walk stays ~1ms
    cold for a signal that is usually ``None`` there.
    """
    current = os.path.abspath(start)
    for _ in range(_MAX_REPO_ROOT_WALK_DEPTH):
        if os.path.exists(os.path.join(current, ".git")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent
    return None


def detect_installed_skills(app_dir: str | None) -> list[str]:
    """Detect Streamlit-shipped agent skills in well-known locations.

    Returns a sorted, deduplicated list of ``"<location>:<harness>:<skill>"``
    tokens. ``location`` is ``home``, ``app``, ``repo``, or ``project`` (the
    in-app installer's resolved root, when distinct from ``app``/``repo``);
    ``harness`` is one of ``agents``, ``claude``, ``codex``, ``copilot``,
    ``cortex``, ``cursor``, ``devin``, ``gemini``, or ``opencode``; ``skill``
    is one of ``_STREAMLIT_SKILL_NAMES``. Never raises: filesystem errors are
    swallowed and produce an empty list.

    The result is cached per ``app_dir`` for the lifetime of the process.
    """
    return list(_detect_installed_skills_cached(app_dir))


# maxsize=2 (not 1) so the two callers' keys can coexist: the page-profile
# telemetry may pass ``None`` (no script-run context) while the skills nudge
# passes ``dirname(main_script_path)``. A size-1 cache would let those evict
# each other and re-walk the filesystem on every alternating call.
@lru_cache(maxsize=2)
def _detect_installed_skills_cached(app_dir: str | None) -> tuple[str, ...]:
    try:
        home = os.path.expanduser("~")
        app = os.path.abspath(app_dir) if app_dir else os.getcwd()
        repo = _find_git_root(app)

        roots: dict[str, str] = {"home": home, "app": app}
        # Skip ``repo`` when it matches ``app`` to avoid double-counting the
        # common case where the app script lives at the repo root. ``normcase``
        # handles case-insensitive filesystems (Windows, default macOS).
        if repo is not None and os.path.normcase(repo) != os.path.normcase(app):
            roots["repo"] = repo

        # Also scan the in-app installer's resolved project root — the very same
        # ``_find_project_root`` the one-click install writes to — so a
        # successful install is always detected, even when it lands in a dir
        # that is neither ``app`` nor the git root (e.g. a monorepo per-package
        # ``.agents``/``.claude``, or a project nested far below its git root).
        # Sharing the resolver (instead of a mirror) keeps install and detection
        # from ever drifting apart.
        project = str(_find_project_root(Path(app)))
        project_nc = os.path.normcase(project)
        if project_nc != os.path.normcase(app) and (
            repo is None or project_nc != os.path.normcase(repo)
        ):
            roots["project"] = project

        tokens: set[str] = set()
        for location, root in roots.items():
            for harness, project_dir, home_skills_dir, agent_home_dir in _HARNESSES:
                # At home level, skip harnesses that aren't installed at all
                # (saves 2 isfile calls per absent harness — common on hosted
                # apps where no skills or harnesses exist).
                if location == "home" and not os.path.isdir(
                    os.path.join(root, agent_home_dir)
                ):
                    continue
                harness_dir = home_skills_dir if location == "home" else project_dir
                for skill in _STREAMLIT_SKILL_NAMES:
                    marker = os.path.join(
                        root, harness_dir, skill, _SKILL_MARKER_FILENAME
                    )
                    if os.path.isfile(marker):
                        tokens.add(f"{location}:{harness}:{skill}")
        return tuple(sorted(tokens))
    except Exception as ex:  # pragma: no cover - defensive
        _LOGGER.debug("Failed to detect installed Streamlit skills", exc_info=ex)
        return ()


def detect_installed_agents() -> list[str]:
    """Detect agent harnesses installed under the user's home directory.

    Returns a sorted, deduplicated list of harness name tokens (``agents``,
    ``claude``, ``codex``, ``copilot``, ``cortex``, ``cursor``, ``devin``,
    ``gemini``, ``opencode``) for each harness whose home-level config directory
    exists. Independent of whether Streamlit-specific skills are installed for
    that harness.

    The result is cached for the lifetime of the process. Never raises:
    filesystem errors are swallowed and produce an empty list.
    """
    return list(_detect_installed_agents_cached())


@lru_cache(maxsize=1)
def _detect_installed_agents_cached() -> tuple[str, ...]:
    try:
        home = os.path.expanduser("~")
        tokens: set[str] = set()
        for harness, _project_dir, _home_skills_dir, agent_home_dir in _HARNESSES:
            if os.path.isdir(os.path.join(home, agent_home_dir)):
                tokens.add(harness)
        return tuple(sorted(tokens))
    except Exception as ex:  # pragma: no cover - defensive
        _LOGGER.debug("Failed to detect installed agents", exc_info=ex)
        return ()


def clear_installed_skills_cache() -> None:
    """Invalidate the cached installed-skills detection.

    Call after installing skills so a subsequent ``detect_installed_skills``
    in the same process re-scans the filesystem instead of returning the
    stale (pre-install) result.
    """
    _detect_installed_skills_cached.cache_clear()


@lru_cache(maxsize=4)
def _log_nudge_suppressed_by_conflict(blocked_paths: tuple[str, ...]) -> None:
    """Warn that the 'install skills' nudge is being withheld, once per blocker set."""
    # Cached purely to deduplicate: the display gate re-evaluates on every script
    # rerun, so an unguarded warning would repeat for as long as the blockers do.
    # Suppression is otherwise entirely silent, which leaves a developer no way to
    # find out why the nudge never appears. Absolute paths are fine here - unlike
    # the installer's ClickExceptions, this reaches only the server log.
    _LOGGER.warning(
        "Not recommending the 'install skills' nudge: %s already exist(s) and "
        "would block a one-click install. Remove to enable it.",
        ", ".join(blocked_paths),
    )


def _one_click_install_would_be_refused(app_dir: str | None) -> bool:
    """Return whether the one-click install the nudge triggers would refuse
    outright, hitting a conflict at every target it could write to.

    Fails open (returns ``False``) on any error, so a probe failure never hides
    the nudge. Deliberately uncached, so removing a blocker re-shows it.
    """
    # Without this the display gate and the installer disagree: a stray non-managed
    # ``developing-with-streamlit`` path with no SKILL.md is invisible to the
    # marker-based detection yet a hard conflict for the installer, so the nudge
    # shows, the install refuses, and the loop repeats every session. The nudge
    # triggers install_skills(global_mode=False), which installs project symlinks
    # or - when symlinks are unsupported (e.g. Windows without Developer Mode) -
    # falls back to a global copy, so both modes are mirrored below using the
    # installer's own resolvers and conflict rules to keep the two from drifting.
    try:
        source_skills_dir = _get_source_skills_dir()
        skill_names = _discover_skills(source_skills_dir)
        if not skill_names:
            return False
        project_root = _find_project_root(Path(app_dir) if app_dir else None)

        # Symlink mode installs every (skill, target) pair, so it only refuses
        # when a real file/dir blocks all of them.
        project_pairs = [
            target_dir / skill_name
            for target_dir in _get_project_target_dirs(project_root)
            for skill_name in skill_names
        ]
        project_all_blocked = bool(project_pairs) and all(
            _symlink_target_would_conflict(path) for path in project_pairs
        )

        # The copy fallback installs only the single global skill, and replaces a
        # real dir rather than conflicting - hence the narrower rule.
        global_pairs = [
            target_dir / _GLOBAL_SKILL_NAME for target_dir in _get_global_target_dirs()
        ]
        global_all_blocked = bool(global_pairs) and all(
            _copy_target_would_conflict(path) for path in global_pairs
        )

        if not project_all_blocked and not global_all_blocked:
            # Neither mode is fully blocked, so the install can make progress.
            return False

        # One mode is fully blocked, so only the mode the installer would actually
        # use decides. Sole branch needing the (cached) symlink probe; a ``None``
        # blocker means symlinks work, so the project install is what runs.
        if _symlink_blocker(project_root, source_skills_dir / skill_names[0]) is None:
            refused, pairs = project_all_blocked, project_pairs
        else:
            refused, pairs = global_all_blocked, global_pairs

        if refused:
            # "Refused" means every pair conflicted, so the pairs ARE the blockers.
            _log_nudge_suppressed_by_conflict(tuple(str(path) for path in pairs))
        return refused
    except (OSError, RuntimeError):
        return False


# The full vocabulary of reasons the nudge can be withheld. A closed set so the
# reason stays safe to emit as a telemetry label; typing it as a Literal makes
# mypy reject a typo or an ad-hoc reason at the return site instead of silently
# minting a new label the analysis queries won't know about. ``conflict``
# deliberately reuses the install-failure reason name for the same cause, so
# "we withheld the nudge" and "we nudged and the install conflicted anyway" are
# comparable in a single query.
_NudgeSuppressionReason = Literal[
    "",  # Not withheld - show the nudge.
    "conflict",  # A one-click install would refuse at every install target.
    "dismissed",  # The user asked never to see it again.
    # Names the stage that failed, not just "error": the sibling telemetry labels
    # are install failures, so a bare "error" would read as one.
    "check_failed",  # The eligibility check raised.
    # Split from check_failed because the fixes differ: a code-path failure is
    # ours, an unreadable install tree is the user's permissions.
    "check_unreadable",  # No install target could be read.
    "headless",  # Headless mode: deployments, CI, SiS.
    "installed",  # The bundled skills are already present.
    "no_agent",  # No AI agent harness on this machine.
    "welcome_hidden",  # The user suppressed startup messaging entirely.
]


# Shared by the nudge display gate and InstallSkillsHandler's action gate.
# Different predicates would give either a nudge whose button refuses, or a
# startup recommendation with no one-click repair to offer.
def agent_harness_present() -> bool:
    """Whether some agent harness would consume the installed skills.

    True when :func:`detect_installed_agents` finds a home-dir harness *or*
    :func:`_is_claude_code_present` reports True (so the installer writes
    ``.claude/skills``). Both the nudge display gate and the install handler
    share this predicate.
    """
    return bool(detect_installed_agents()) or _is_claude_code_present()


def should_show_skills_nudge(app_dir: str | None = None) -> bool:
    """Return whether the in-app "install skills" nudge should be shown.

    Thin wrapper over :func:`nudge_suppression_reason` for callers that only
    need the yes/no answer; see it for the gating rules and error behavior.
    """
    return not nudge_suppression_reason(app_dir)


def nudge_suppression_reason(app_dir: str | None = None) -> _NudgeSuppressionReason:
    """Return why the in-app "install skills" nudge is being withheld, or ``""``
    when it should be shown.

    The nudge is shown only for interactive local development where
    :func:`agent_harness_present` reports True and the bundled skills are not
    already usable: either :func:`detect_installed_skills` finds no marker, or
    :func:`_install_completeness` reports ``partial`` - our install missing one of
    its own target dirs. Also withheld once the user dismisses it, and when a
    one-click install would conflict at every target, so nobody is nudged toward
    an install that can only fail. The startup recommendation gates on the same
    completeness rule via :func:`are_skills_installed`.

    Parameters
    ----------
    app_dir
        Directory of the running app's main script, used to detect
        project-local skills. Pass the same value the page-profile telemetry
        uses (``dirname(main_script_path)``) so both share the cached
        detection result. Falls back to the current working directory when
        ``None``.

    Notes
    -----
    Best-effort: the nudge is withheld rather than guessed whenever the check
    cannot answer, so a detection failure never blocks app startup or surfaces a
    spurious nudge - ``"check_failed"`` when the check raised, and
    ``"check_unreadable"`` when every install target was unreadable. These are
    *reasons*, not falsy values: the nudge stays hidden either way.
    """
    from streamlit import config

    try:
        if config.get_option("server.headless"):
            # Don't nudge in headless mode (e.g. deployments, CI, SiS).
            return "headless"
        if config.get_option("logger.hideWelcomeMessage"):
            return "welcome_hidden"
        if _nudge_dismissed_marker_path().exists():
            return "dismissed"
        # An agent must be present, and our skills must not be installed yet.
        # Either detector counts - see agent_harness_present(), which the in-app
        # install handler's action gate shares so the two cannot drift.
        if not agent_harness_present():
            return "no_agent"
        # A found marker is not proof the agent can load the skill: it may sit
        # in .agents/skills while Claude Code, which reads only .claude/skills,
        # has nothing. So of the states a found marker can pair with, only
        # ``partial`` - our install missing one of its own targets - keeps the
        # nudge, whose one-click install is exactly that repair. A marker from a
        # harness we do not install for (a hand-placed .cursor/skills copy, say)
        # suppresses: that user is already set up.
        completeness = _install_completeness(app_dir)
        if detect_installed_skills(app_dir) and completeness != "partial":
            return "installed"
        # Every target dir raised, so we cannot tell whether skills are
        # installed. Withhold: the user's setup may be fine, and the install
        # we'd offer would hit the same error.
        # Own label (not check_failed): this is a permissions issue to
        # investigate, not a code bug.
        if completeness == "unknown":
            return "check_unreadable"
        # No usable install found. Withhold only on a deterministic conflict at
        # every target; the other always-fail causes (missing bundled package, a
        # copy that errors on permissions/path-length) stay fail-open, since those
        # can resolve without the user removing anything.
        if _one_click_install_would_be_refused(app_dir):
            return "conflict"
        return ""
    except Exception:  # pragma: no cover - defensive
        return "check_failed"


# SHA-256 digests of every file in every official release of the global
# meta-skill, hashed after normalizing line endings to LF, keyed by path inside
# the skill folder. The update replaces a global copy only when all its files are
# listed here, so it leaves alone:
# - a copy the user edited
# - another author's skill with the same name
# - a copy of the full bundled skill
# - a copy from a newer release, so an older Streamlit never downgrades it
# When you change a meta-skill file, add its new digest and keep the old ones;
# test_shipped_meta_skill_files_are_listed_as_official fails and prints the
# digest to add. Label new digests on `develop` with the next unreleased minor
# version (`lib/pyproject.toml` stays on the latest released version until the
# next release is cut). When you remove a file, keep its path and digests here:
# the update never deletes files, so existing copies keep it and would otherwise
# stop counting as official. Never revert a file to an earlier release's exact
# content, or an older Streamlit could take the newer copy for an outdated one
# and replace it.
_META_SKILL_DIGESTS: Final[dict[str, frozenset[str]]] = {
    "SKILL.md": frozenset(
        {
            # streamlit/agent-skills v1, and Streamlit 1.60-1.66.
            "e4db5baf3eab471482e0f76f20b78f1e7994e405df6181c90f8c3efb1537bdc8",
            # Streamlit 1.67.
            "af871722576bc982344b9515dfddb337ce272fad0b84ad8f5919c6dae64b8e84",
            # Streamlit 1.68.
            "e6a7880da2778ac4f86cea79c333fd5b0798fa8a03cf6a9939cd1945c6d7b5e2",
            # Streamlit 1.69.
            "e92ac0972d71fed2cef47a12c7074ae95764373c7d5c3efa04de26a93ee87028",
            # Streamlit 1.70.
            "0f19b9cf5ba2c1aa156d0ecff06a05303c6e9a86931283dd9098ed0273c4c7fa",
        }
    ),
    "scripts/discover.py": frozenset(
        {
            # streamlit/agent-skills v1.
            "6a037302c69e678f50b075ebec1ea3845c59737c20135acdcb1907153f1d5bf3",
            # Streamlit 1.60-1.65.
            "e2a5a018b50616ab857958b00465136263e3ac83ba08e1aa7d5fa69c6c9ec0b8",
            # Streamlit 1.66.
            "63f5c1079f3540dd636536244058726d76f6528bbc6e3dfd3cdb18fd1fe56d3d",
            # Streamlit 1.67-1.68.
            "a6959d8d38e30ab5cbf7f3582a2b56e46504abe9505f685db77f2cc3d73d252f",
            # Streamlit 1.69.
            "8b0bbc64abe53c777c82a6855edda919da30de4367a6c6735d95f62d9e502a65",
            # Streamlit 1.70.
            "9cd07b58dbe45161200760bd63707679328d9d0ea5e3cd6d5bdd362fe4d0962c",
            "253a4f6ab33434a19d8f37f652419700309d769346524eff0a8b9fdca9ecc343",
        }
    ),
}

# No official meta-skill file is this large, so the update treats a copy with a
# larger file as unofficial without reading it.
_MAX_META_SKILL_FILE_BYTES: Final = 256 * 1024


def _skill_files(folder: Path) -> Iterator[Path]:
    """Yield the paths of a skill folder's files, relative to it.

    Names are sorted within each folder, and a folder's files come before its
    subfolders' files. Skips hidden files and folders and ``__pycache__``, which
    are not part of a skill. Does not descend into symlinked folders, but does
    descend into Windows junctions, which ``_writes_follow_no_symlinks`` then
    rejects. Raises ``OSError`` when a folder cannot be listed, so a partial
    listing never passes for the whole skill.
    """

    def raise_error(error: OSError) -> None:
        raise error

    for root, dirs, names in os.walk(folder, onerror=raise_error):
        dirs[:] = sorted(
            name for name in dirs if not name.startswith(".") and name != "__pycache__"
        )
        for name in sorted(names):
            if not name.startswith("."):
                yield Path(root, name).relative_to(folder)


def _meta_skill_digest(path: Path) -> str:
    """Return the SHA-256 digest of a file with its line endings normalized to LF."""
    # SHA-256 rather than util.calc_hash, whose algorithm differs on FIPS
    # builds: the digests in _META_SKILL_DIGESTS must match on every machine.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _is_real_directory_stat(info: os.stat_result) -> bool:
    """Whether an ``lstat`` result is a directory rather than a link to one.

    A symlink reports a link mode, but a Windows junction reports a directory
    mode, so a reparse tag also counts as a link. Skill managers such as
    ``npx skills`` link agent folders with junctions on Windows.
    """
    return stat.S_ISDIR(info.st_mode) and not getattr(info, "st_reparse_tag", 0)


def _is_real_directory(path: Path) -> bool:
    """Whether ``path`` is a directory and not a symlink or junction to one.

    Reports ``False`` when the path is missing or cannot be read.
    """
    try:
        return _is_real_directory_stat(path.lstat())
    except OSError:
        return False


def _digests_if_official(folder: Path) -> dict[str, str] | None:
    """Map each file of an installed copy to its digest, if all are official.

    Returns ``None`` at the first file that is not a regular file, is too large,
    or is in no official release, so an unrelated folder is never read in full.
    Raises ``OSError`` when a file or folder cannot be read, so a copy that is
    only partly visible is never taken for official.
    """
    digests: dict[str, str] = {}
    for relative in _skill_files(folder):
        name = relative.as_posix()
        official = _META_SKILL_DIGESTS.get(name)
        if official is None:
            return None
        path = folder / relative
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_META_SKILL_FILE_BYTES:
            return None
        digest = _meta_skill_digest(path)
        if digest not in official:
            return None
        digests[name] = digest
    return digests


def _writes_follow_no_symlinks(target: Path, files: list[Path]) -> bool:
    """Whether writing ``files`` into ``target`` follows no symlink or junction.

    Each destination must be missing or a regular file, and each parent folder
    missing or a real directory, so an update never writes outside the skill
    folder.
    """
    for relative in files:
        parts = relative.parts
        for depth in range(1, len(parts) + 1):
            try:
                info = target.joinpath(*parts[:depth]).lstat()
            except FileNotFoundError:
                # Nothing below exists either; the update creates it.
                break
            if depth == len(parts):
                if not stat.S_ISREG(info.st_mode):
                    return False
            elif not _is_real_directory_stat(info):
                return False
    return True


def _replace_file(source: Path, destination: Path) -> None:
    """Replace ``destination`` with a copy of ``source`` in a single rename.

    A reader sees either the old or the new file, never a partial one. An
    existing file keeps its permissions; a new one gets the source's, plus
    owner write.
    """
    try:
        mode = stat.S_IMODE(destination.lstat().st_mode)
    except FileNotFoundError:
        mode = stat.S_IMODE(source.stat().st_mode) | stat.S_IWUSR
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
    )
    try:
        with os.fdopen(fd, "wb") as temp_file:
            temp_file.write(source.read_bytes())
        os.chmod(temp_name, mode)
        os.replace(temp_name, destination)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp_name)
        raise


def _update_meta_skill_copy(
    source: Path, target: Path, bundled: dict[str, str]
) -> bool:
    """Update the meta-skill copy at ``target`` if it is an older official release.

    Returns whether it updated the copy. ``bundled`` maps each bundled file to
    its digest, in write order. Skips a copy that is, or contains, a symlink or
    Windows junction, because whoever created the link, such as another skill
    manager, owns its target. A linked folder above the copy, such as a
    ``~/.claude/skills`` kept in a dotfiles repository, is followed like a real
    one.
    """
    if not _is_real_directory(target):
        return False
    # A copy that an interrupted update left half-replaced still counts as
    # official, because each file's digests are listed separately, so the next
    # start finishes the update.
    installed = _digests_if_official(target)
    if installed is None or "SKILL.md" not in installed:
        return False
    if all(installed.get(name) == digest for name, digest in bundled.items()):
        return False
    files = [Path(name) for name in bundled]
    if not _writes_follow_no_symlinks(target, files):
        return False
    for relative in files:
        _replace_file(source / relative, target / relative)
    return True


def update_global_skills() -> None:
    """Update outdated official copies of the meta-skill in the home directory.

    Checks the ``developing-with-streamlit`` folder in every agent harness's
    home-level skills directory (``~/.agents/skills``, ``~/.claude/skills``,
    and so on) and replaces it with the bundled meta-skill when every file in
    it is from an official release listed in :data:`_META_SKILL_DIGESTS`.
    Prints one line when it updated a copy, unless ``logger.hideWelcomeMessage``
    is set.

    Never raises. Logs a failure at debug level and leaves that copy as it was,
    so the next start tries again.
    """
    try:
        source = _get_meta_skill_dir() / _GLOBAL_SKILL_NAME
        names = [relative.as_posix() for relative in _skill_files(source)]
        if "SKILL.md" not in names:
            return
        bundled = {
            name: _meta_skill_digest(source / name)
            for name in names
            if name != "SKILL.md"
        }
        # The update writes files in this order, with SKILL.md last, so agents
        # only see the new instructions once the scripts they call are in place.
        bundled["SKILL.md"] = _meta_skill_digest(source / "SKILL.md")
        home = Path.home()
    except Exception as ex:
        _LOGGER.debug("Could not read the bundled Streamlit meta-skill", exc_info=ex)
        return
    if any(
        digest not in _META_SKILL_DIGESTS.get(name, frozenset())
        for name, digest in bundled.items()
    ):
        # Writing unlisted files, such as a meta-skill edited in a development
        # checkout, would leave copies that no later release can update.
        _LOGGER.debug("Not updating global Streamlit skills: unlisted bundled files")
        return

    updated: list[Path] = []
    for _harness, _project_dir, home_skills_dir, _agent_home_dir in _HARNESSES:
        skills_dir = home / home_skills_dir
        try:
            if _update_meta_skill_copy(
                source, skills_dir / _GLOBAL_SKILL_NAME, bundled
            ):
                updated.append(skills_dir)
        except Exception as ex:
            _LOGGER.debug(
                "Could not update the Streamlit skill in %s", skills_dir, exc_info=ex
            )

    if not updated:
        return
    try:
        from streamlit import config

        if config.get_option("logger.hideWelcomeMessage"):
            return
        locations = ", ".join(
            str(_get_display_path(path, home, use_tilde=True)) for path in updated
        )
        _safe_echo(f"  Updated the global Streamlit agent skills ({locations}).")
        _safe_echo()
    except Exception as ex:
        _LOGGER.debug("Could not report the updated Streamlit skills", exc_info=ex)
