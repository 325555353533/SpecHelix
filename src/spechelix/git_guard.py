"""Small read-only guard for Git inputs that a USN journal cannot cover.

The local ``.git`` directory is covered by the USN adapter.  This guard covers
the remaining inputs: global/system/included config files, ``core.excludesFile``
and custom index files.  Those are tiny files, so their content hashes are
checked before and after a fast read.  If their location or meaning cannot be
captured safely, fast mode is declined instead of guessing.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

_GIT_ENV_NAMES = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_CONFIG",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_NOSYSTEM",
    "GIT_CONFIG_SYSTEM",
    "GIT_CEILING_DIRECTORIES",
    "GIT_DISCOVERY_ACROSS_FILESYSTEM",
    "HOME",
    "USERPROFILE",
    "XDG_CONFIG_HOME",
    "PATH",
)
_GIT_CONFIG_ENV_PREFIXES = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")


@dataclass(frozen=True, slots=True)
class GitGuard:
    """Files and environment values whose change can alter Git's source view."""

    external_files: tuple[Path, ...]
    git_directories: tuple[Path, ...]
    invalidate_paths: tuple[Path, ...]
    is_git_repo: bool = False

    def _environment_token(self) -> str:
        values: dict[str, str] = {}
        for name in _GIT_ENV_NAMES:
            values[name] = os.environ.get(name, "")
        for name in sorted(os.environ):
            if name.startswith(_GIT_CONFIG_ENV_PREFIXES):
                values[name] = os.environ[name]
        values["git-executable"] = shutil.which("git") or ""
        encoded = json.dumps(values, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _file_token(self, path: Path) -> str | None:
        try:
            if path.is_file():
                digest = hashlib.sha256()
                with path.open("rb") as handle:
                    for chunk in iter(lambda: handle.read(1024 * 128), b""):
                        digest.update(chunk)
                return "file:" + digest.hexdigest()
            if path.exists():
                return None
            return "missing"
        except OSError:
            return None

    def token(self) -> str | None:
        digest = hashlib.sha256(self._environment_token().encode("ascii"))
        for path in self.external_files:
            file_token = self._file_token(path)
            if file_token is None:
                return None
            digest.update(path.as_posix().encode("utf-8", errors="surrogateescape"))
            digest.update(b"\0")
            digest.update(file_token.encode("ascii"))
            digest.update(b"\0")
        return digest.hexdigest()


def _run(root: Path, args: list[str]) -> subprocess.CompletedProcess[bytes] | None:
    git = shutil.which("git")
    if git is None:
        return None
    env = os.environ.copy()
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        return subprocess.run(
            [git, "-C", str(root), *args],
            capture_output=True,
            timeout=20,
            check=False,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _configured_path(root: Path, value: str, git_home: Path) -> Path:
    if value == "~":
        return git_home
    if value.startswith("~/") or value.startswith("~\\"):
        return git_home / value[2:]
    expanded = Path(os.path.expanduser(value))
    return expanded if expanded.is_absolute() else root / expanded


def _rev_parse(
    root: Path,
) -> tuple[dict[str, str] | None, str | None]:
    result = _run(
        root,
        [
            "rev-parse",
            "--show-toplevel",
            "--absolute-git-dir",
            "--git-common-dir",
            "--path-format=absolute",
            "--git-path",
            "index",
        ],
    )
    if result is None or result.returncode != 0:
        return None, None
    lines = [
        line.rstrip(b"\r").decode("utf-8", errors="surrogateescape")
        for line in result.stdout.splitlines()
        if line.rstrip(b"\r")
    ]
    if len(lines) < 4:
        return None, "git-location-unavailable"
    return {
        "top": lines[0],
        "git_dir": lines[1],
        "common": lines[2],
        "index": lines[3],
    }, None


def _config_paths(
    root: Path,
) -> tuple[set[Path], set[Path], str | None, str | None, str | None]:
    """Return effective config locations, ``core.excludesFile`` and an error."""

    result = _run(root, ["config", "--list", "--show-origin", "--includes", "-z"])
    if result is None:
        return set(), set(), None, None, "git-config-unavailable"
    if result.returncode != 0:
        return set(), set(), None, None, "git-config-unavailable"
    tokens = result.stdout.split(b"\0")
    origins: set[Path] = set()
    excludes_text: str | None = None
    has_include = False
    for index in range(0, len(tokens) - 1, 2):
        origin_token, key_value = tokens[index], tokens[index + 1]
        text = origin_token.decode("utf-8", errors="surrogateescape")
        if not text.startswith("file:"):
            pass
        else:
            origins.add(Path(text[5:]))
        if b"\n" in key_value:
            key, value = key_value.split(b"\n", 1)
            normalized_key = key.rstrip(b"\r").lower()
            if normalized_key == b"core.excludesfile":
                excludes_text = value.rstrip(b"\r\n").decode(
                    "utf-8", errors="surrogateescape"
                )
            if normalized_key == b"include.path" or normalized_key.startswith(
                b"includeif."
            ):
                has_include = True
    if has_include:
        return set(), set(), None, None, "git-config-includes-unsupported"
    outside: set[Path] = set()
    inside: set[Path] = set()
    for origin in origins:
        try:
            if not origin.is_absolute():
                origin = root / origin
            else:
                origin = Path(os.path.expanduser(os.fspath(origin)))
            if not origin.exists():
                continue
            if not origin.is_file():
                return set(), set(), None, None, "git-config-unavailable"
            if b"[include" in origin.read_bytes().lower():
                return set(), set(), None, None, "git-config-includes-unsupported"
            resolved = origin.resolve()
            if resolved.is_relative_to(root):
                inside.add(resolved)
            else:
                outside.add(resolved)
        except (OSError, ValueError):
            return set(), set(), None, None, "git-config-unavailable"
    return outside, inside, excludes_text, None, None


def capture_git_guard(root: Path | str) -> tuple[GitGuard | None, str | None]:
    """Capture the Git inputs; None disables fast for this mirror."""

    root = Path(root).resolve()
    git_available = shutil.which("git") is not None
    git_directories: set[Path] = set()
    invalidate: set[Path] = set()
    external: set[Path] = set()

    homes: list[Path] = []
    for raw_home in (
        os.environ.get("HOME"),
        os.environ.get("USERPROFILE"),
        os.fspath(Path.home()),
    ):
        if raw_home:
            candidate_home = Path(raw_home)
            if candidate_home not in homes:
                homes.append(candidate_home)
    xdg_env = os.environ.get("XDG_CONFIG_HOME")
    xdg_roots = (
        [_configured_path(root, xdg_env, homes[0])]
        if xdg_env
        else [home / ".config" for home in homes]
    )

    global_candidates: list[Path] = []
    global_env = os.environ.get("GIT_CONFIG_GLOBAL")
    if global_env:
        if os.fspath(global_env) not in {os.devnull, "nul", "/dev/null"}:
            global_candidates.append(_configured_path(root, global_env, homes[0]))
    else:
        for home in homes:
            global_candidates.append(home / ".gitconfig")
        for xdg in xdg_roots:
            global_candidates.append(xdg / "git" / "config")

    system_candidates: list[Path] = []
    system_env = os.environ.get("GIT_CONFIG_SYSTEM")
    if system_env and os.fspath(system_env) not in {os.devnull, "nul", "/dev/null"}:
        system_candidates.append(_configured_path(root, system_env, homes[0]))
    elif not os.environ.get("GIT_CONFIG_NOSYSTEM"):
        if os.name == "nt":
            system_candidates.append(Path("C:/Program Files/Git/etc/gitconfig"))
        else:
            system_candidates.append(Path("/etc/gitconfig"))
        exec_path = _run(root, ["--exec-path"])
        if exec_path is not None and exec_path.returncode == 0:
            text = exec_path.stdout.rstrip(b"\r\n").decode("utf-8", errors="replace")
            if text:
                exec_dir = Path(text)
                if len(exec_dir.parents) >= 3:
                    system_candidates.append(exec_dir.parents[2] / "etc" / "gitconfig")

    if git_available:
        outside, inside, excludes_text, _, error = _config_paths(root)
        if error is not None:
            return None, error
        external.update(outside)
        invalidate.update(inside)
        default_ignore_candidates = {
            *(xdg / "git" / "ignore" for xdg in xdg_roots),
            *(home / ".config" / "git" / "ignore" for home in homes),
        }
        for candidate in default_ignore_candidates:
            try:
                if os.fspath(candidate) in {os.devnull, "nul", "/dev/null"}:
                    continue
                if candidate.exists() and not candidate.is_file():
                    return None, "git-config-unavailable"
                external.add(candidate.resolve() if candidate.exists() else candidate)
            except OSError:
                return None, "git-config-unavailable"
        for candidate in (*global_candidates, *system_candidates):
            if os.fspath(candidate) in {os.devnull, "nul", "/dev/null"}:
                continue
            try:
                if candidate.exists() and candidate.is_file():
                    external.add(candidate.resolve())
                elif candidate.exists():
                    return None, "git-config-unavailable"
                else:
                    external.add(candidate)  # detect creation of a new config file
            except OSError:
                return None, "git-config-unavailable"

    parsed, repo_error = _rev_parse(root) if git_available else (None, None)
    if repo_error is not None:
        return None, repo_error
    repo = False
    if parsed is not None:
        try:
            repo = Path(parsed["top"]).resolve() == root
        except (OSError, ValueError):
            return None, "git-location-unavailable"
    if repo:
        try:
            git_dir = Path(parsed["git_dir"]).resolve()
            common_text = parsed["common"]
            common_dir = (root / common_text).resolve() if common_text else git_dir
        except (OSError, ValueError):
            return None, "git-location-unavailable"
        for directory in (git_dir, common_dir):
            if not directory.is_relative_to(root):
                return None, "external-git-metadata"
            git_directories.add(directory)
        if excludes_text:
            excludes = _configured_path(root, excludes_text, homes[0])
            try:
                resolved = excludes.resolve()
            except (OSError, ValueError):
                return None, "git-excludes-unavailable"
            if resolved.is_relative_to(root):
                invalidate.add(resolved)
            else:
                external.add(resolved)
        try:
            index_path = Path(parsed["index"]).resolve()
        except (OSError, ValueError):
            return None, "git-location-unavailable"
        if index_path.is_relative_to(root):
            invalidate.add(index_path)
        else:
            external.add(index_path)

    guard = GitGuard(
        external_files=tuple(sorted(external, key=lambda path: path.as_posix())),
        git_directories=tuple(sorted(git_directories, key=lambda path: path.as_posix())),
        invalidate_paths=tuple(sorted(invalidate, key=lambda path: path.as_posix())),
        is_git_repo=repo,
    )
    if guard.token() is None:
        return None, "git-config-unavailable"
    return guard, None
