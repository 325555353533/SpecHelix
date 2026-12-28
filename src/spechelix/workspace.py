"""Workspace layout, initialization, configuration, and manifest I/O."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION, __version__
from .errors import ChangeNotFoundError, HelixError, NotInitializedError
from .models import TRACKS, ChangeManifest
from .templates import (
    agents_block,
    skill_markdown,
)
from .templates import config as config_template
from .templates import constitution as constitution_template
from .util import (
    atomic_write_text,
    read_json,
    utc_now,
    validate_capability,
    validate_change_id,
    validate_track,
    write_json,
)

HELIX_DIR = ".spechelix"
AGENTS_BEGIN = "<!-- spechelix:begin"
AGENTS_END = "<!-- spechelix:end -->"
AGENT_CHOICES = ("generic", "claude", "codex", "cursor", "all")
ADAPTER_FILES = {
    "claude": ".claude/skills/spechelix/SKILL.md",
    "codex": ".agents/skills/spechelix/SKILL.md",
    "cursor": ".cursor/rules/spechelix.mdc",
}
_CONFIG_KEYS = {
    "schema_version",
    "project",
    "created_at",
    "updated_at",
    "generator_version",
    "default_track",
    "adapters",
    "sensitive_capabilities",
}


@dataclass(frozen=True, slots=True)
class Workspace:
    """A loaded SpecHelix project rooted at *root*."""

    root: Path
    config: dict[str, Any]

    @property
    def helix_dir(self) -> Path:
        return self.root / HELIX_DIR

    @property
    def specs_dir(self) -> Path:
        return self.helix_dir / "specs"

    @property
    def changes_dir(self) -> Path:
        return self.helix_dir / "changes"

    @property
    def archive_dir(self) -> Path:
        return self.helix_dir / "archive"

    @property
    def constitution_path(self) -> Path:
        return self.helix_dir / "constitution.md"

    @property
    def project(self) -> str:
        return str(self.config["project"])

    @property
    def default_track(self) -> str:
        return str(self.config["default_track"])

    @property
    def adapters(self) -> list[str]:
        raw = self.config.get("adapters", ["generic"])
        return [str(item) for item in raw] if isinstance(raw, list) else ["generic"]

    @property
    def sensitive_capabilities(self) -> list[str]:
        raw = self.config.get("sensitive_capabilities", [])
        return [str(item) for item in raw] if isinstance(raw, list) else []

    # ------------------------------------------------------------------ lifecycle

    @classmethod
    def load(cls, root: Path | str) -> Workspace:
        root_path = Path(root).resolve()
        config_path = root_path / HELIX_DIR / "config.json"
        if not config_path.is_file():
            raise NotInitializedError(root_path)
        config = _validate_config(read_json(config_path, what="SpecHelix config"))
        return cls(root=root_path, config=config)

    @classmethod
    def init(
        cls,
        root: Path | str,
        *,
        project: str | None = None,
        default_track: str | None = None,
        agent: str = "generic",
        force: bool = False,
    ) -> Workspace:
        root_path = Path(root).resolve()
        if agent not in AGENT_CHOICES:
            raise HelixError(f"Agent adapter must be one of: {', '.join(AGENT_CHOICES)}.")
        helix = root_path / HELIX_DIR
        config_path = helix / "config.json"
        fresh = not config_path.is_file()

        if not fresh and not force:
            raise HelixError(
                f"SpecHelix is already initialized at {root_path}. "
                "Use 'spechelix init --force' to refresh generated adapters without touching specs, changes, or the constitution.",
                exit_code=2,
            )

        if fresh:
            project_name = (project or root_path.name).strip()
            if not project_name or len(project_name) > 80 or "\n" in project_name:
                raise HelixError("Project name must be a single non-empty line of at most 80 characters.")
            track = validate_track(default_track or "standard")
            now = utc_now()
            config = config_template(project_name, track, sorted(_agents_for(agent)), now)
            config["generator_version"] = __version__
            config["updated_at"] = now
        else:
            existing = _validate_config(read_json(config_path, what="SpecHelix config"))
            adapters = set(existing.get("adapters", ["generic"])) | _agents_for(agent)
            if project is not None and project.strip():
                existing["project"] = project.strip()[:80]
            if default_track is not None:
                existing["default_track"] = validate_track(default_track)
            existing["adapters"] = sorted(adapters)
            existing["generator_version"] = __version__
            existing["updated_at"] = utc_now()
            config = existing

        # Validate the managed block before creating or refreshing any files.
        agents_path = root_path / "AGENTS.md"
        agents_text = _render_agents_md(agents_path)
        for directory in (
            helix,
            root_path / ".spechelix" / "specs",
            root_path / ".spechelix" / "changes",
            root_path / ".spechelix" / "archive",
            root_path / ".spechelix" / "skills" / "spechelix",
        ):
            directory.mkdir(parents=True, exist_ok=True)

        if not (helix / "constitution.md").is_file():
            atomic_write_text(
                helix / "constitution.md",
                constitution_template(str(config["project"]), utc_now()[:10]),
            )
        _install_adapters(root_path, _agents_for(agent) | set(config["adapters"]))
        atomic_write_text(agents_path, agents_text)
        write_json(config_path, config)
        return cls(root=root_path, config=config)

    # ------------------------------------------------------------------ paths

    def change_dir(self, change_id: str) -> Path:
        validate_change_id(change_id)
        path = self.changes_dir / change_id
        if not path.is_dir():
            raise ChangeNotFoundError(change_id)
        return path

    def canonical_path(self, capability: str) -> Path:
        validate_capability(capability)
        return self.specs_dir / capability / "spec.md"

    def active_change_ids(self) -> list[str]:
        if not self.changes_dir.is_dir():
            return []
        return sorted(
            child.name
            for child in self.changes_dir.iterdir()
            if child.is_dir() and not child.name.startswith(".") and child.name != "__pycache__"
        )

    def archived_change_ids(self) -> list[str]:
        """Return archived change ids (date prefix stripped); ignores unreadable directories."""

        result: list[str] = []
        if not self.archive_dir.is_dir():
            return result
        for child in self.archive_dir.iterdir():
            if not child.is_dir() or child.name.startswith("."):
                continue
            manifest_path = child / "manifest.json"
            if manifest_path.is_file():
                try:
                    data = read_json(manifest_path)
                    if isinstance(data, dict) and isinstance(data.get("change_id"), str):
                        result.append(data["change_id"])
                        continue
                except HelixError:
                    pass
            parts = child.name.split("-", 3)
            result.append(parts[3] if len(parts) == 4 else child.name)
        return sorted(set(result))

    def is_archived_id(self, change_id: str) -> bool:
        return change_id in set(self.archived_change_ids())

    def canonical_spec_paths(self) -> list[Path]:
        if not self.specs_dir.is_dir():
            return []
        return sorted(
            path / "spec.md"
            for path in self.specs_dir.iterdir()
            if path.is_dir() and not path.name.startswith(".")
        )

    # ------------------------------------------------------------------ manifests

    def read_manifest(self, change_dir: Path) -> ChangeManifest:
        data = read_json(change_dir / "change.json", what="change manifest")
        return validate_manifest_data(data, expected_id=change_dir.name)

    def parse_manifest(
        self, change_dir: Path
    ) -> tuple[ChangeManifest | None, list[str]]:
        path = change_dir / "change.json"
        if not path.is_file():
            return None, ["change.json is missing"]
        try:
            data = read_json(path, what="change manifest")
            return validate_manifest_data(data, expected_id=change_dir.name), []
        except HelixError as exc:
            return None, [exc.message]

    def write_manifest(self, change_dir: Path, manifest: ChangeManifest) -> None:
        write_json(change_dir / "change.json", manifest.to_dict())


def _agents_for(agent: str) -> set[str]:
    if agent == "all":
        return {"generic", "claude", "codex", "cursor"}
    return {"generic", agent} if agent != "generic" else {"generic"}


def _cursor_rule() -> str:
    skill = skill_markdown()
    body = skill
    if skill.startswith("---\n"):
        end = skill.find("\n---\n", 4)
        if end != -1:
            body = skill[end + len("\n---\n") :].lstrip("\n")
    return (
        "---\n"
        "description: SpecHelix evidence-gated SDD workflow; use for planning, implementing, reviewing, and archiving changes.\n"
        "alwaysApply: false\n"
        "---\n\n" + body
    )


def _install_adapters(root: Path, adapters: set[str]) -> None:
    skill = skill_markdown()
    atomic_write_text(root / HELIX_DIR / "skills" / "spechelix" / "SKILL.md", skill)
    for name in sorted(adapters):
        if name == "generic":
            continue
        rel = ADAPTER_FILES[name]
        content = _cursor_rule() if name == "cursor" else skill
        atomic_write_text(root / rel, content)


def _render_agents_md(path: Path) -> str:
    """Replace only a single, unambiguous managed block, preserving user text."""

    existing = path.read_bytes().decode("utf-8") if path.exists() else ""
    newline = "\r\n" if "\r\n" in existing else "\n"
    block = agents_block().strip().replace("\n", newline)
    begin = existing.find(AGENTS_BEGIN)
    end = existing.find(AGENTS_END)
    if begin == end == -1:
        if existing and not existing.endswith(newline):
            existing += newline
        if existing and not existing.endswith(newline * 2):
            existing += newline
        return existing + block + newline
    if (
        existing.count(AGENTS_BEGIN) != 1
        or existing.count(AGENTS_END) != 1
        or end < begin
        or not existing.startswith((" ", "\t", "-->"), begin + len(AGENTS_BEGIN))
        or "-->" not in existing[begin:end].splitlines()[0]
    ):
        raise HelixError(
            "AGENTS.md has a malformed SpecHelix managed block. "
            "Keep exactly one ordered pair of begin/end markers or remove both, then rerun init."
        )
    return existing[:begin] + block + existing[end + len(AGENTS_END):]


def _validate_config(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise HelixError("Invalid SpecHelix config: expected a JSON object.")
    unknown = sorted(set(data) - _CONFIG_KEYS)
    if unknown:
        raise HelixError(f"Invalid SpecHelix config: unknown field(s) {', '.join(unknown)}.")
    schema = data.get("schema_version")
    if schema != SCHEMA_VERSION:
        raise HelixError(
            f"Unsupported SpecHelix config schema_version {schema!r}; this build supports {SCHEMA_VERSION}."
        )
    project = data.get("project")
    if not isinstance(project, str) or not project.strip():
        raise HelixError("Invalid SpecHelix config: 'project' must be a non-empty string.")
    track = data.get("default_track")
    if not isinstance(track, str) or track not in TRACKS:
        raise HelixError("Invalid SpecHelix config: 'default_track' must be light, standard, or deep.")
    adapters = data.get("adapters", ["generic"])
    if not isinstance(adapters, list) or not all(
        isinstance(item, str) and item in {"generic", "claude", "codex", "cursor"} for item in adapters
    ):
        raise HelixError("Invalid SpecHelix config: 'adapters' contains unsupported entries.")
    sensitive = data.get("sensitive_capabilities", [])
    if not isinstance(sensitive, list):
        raise HelixError("Invalid SpecHelix config: 'sensitive_capabilities' must be a list of capability names.")
    clean_sensitive: list[str] = []
    for item in sensitive:
        if not isinstance(item, str):
            raise HelixError("Invalid SpecHelix config: 'sensitive_capabilities' entries must be strings.")
        try:
            clean_sensitive.append(validate_capability(item))
        except HelixError as exc:
            raise HelixError(f"Invalid SpecHelix config sensitive_capabilities: {exc.message}") from exc
    result = dict(data)
    result["sensitive_capabilities"] = sorted(set(clean_sensitive))
    return result


def validate_manifest_data(data: Any, *, expected_id: str | None = None) -> ChangeManifest:
    """Strictly validate a change.json payload."""

    if not isinstance(data, dict):
        raise HelixError("Invalid change manifest: expected a JSON object.")
    allowed = {
        "schema_version",
        "id",
        "title",
        "track",
        "author",
        "created_at",
        "baseline",
        "history",
    }
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise HelixError(f"Invalid change manifest: unknown field(s) {', '.join(unknown)}.")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise HelixError(
            f"Invalid change manifest: schema_version must be {SCHEMA_VERSION}."
        )
    change_id = data.get("id")
    try:
        validate_change_id(change_id)  # type: ignore[arg-type]
    except HelixError as exc:
        raise HelixError(f"Invalid change manifest: {exc.message}") from exc
    if expected_id is not None and change_id != expected_id:
        raise HelixError(
            f"Invalid change manifest: id '{change_id}' does not match directory '{expected_id}'."
        )
    title = data.get("title")
    if not isinstance(title, str) or not title.strip() or len(title) > 200 or "\n" in title:
        raise HelixError("Invalid change manifest: title must be a single non-empty line (<=200 chars).")
    track = data.get("track")
    if not isinstance(track, str) or track not in TRACKS:
        raise HelixError("Invalid change manifest: track must be light, standard, or deep.")
    author = data.get("author")
    if not isinstance(author, str) or not author.strip() or len(author) > 80:
        raise HelixError("Invalid change manifest: author must be a non-empty string (<=80 chars).")
    created_at = data.get("created_at")
    if not isinstance(created_at, str) or not created_at.strip():
        raise HelixError("Invalid change manifest: created_at must be a non-empty string.")
    baseline = data.get("baseline")
    if not isinstance(baseline, dict):
        raise HelixError("Invalid change manifest: baseline must be an object.")
    clean_baseline: dict[str, str | None] = {}
    for key, value in baseline.items():
        try:
            validate_capability(key)
        except HelixError as exc:
            raise HelixError(f"Invalid change manifest baseline: {exc.message}") from exc
        if value is not None and (
            not isinstance(value, str)
            or len(value) != 64
            or any(ch not in "0123456789abcdef" for ch in value)
        ):
            raise HelixError(
                f"Invalid change manifest baseline for '{key}': expected null or a lowercase SHA-256."
            )
        clean_baseline[key] = value
    history = data.get("history", [])
    if not isinstance(history, list) or not all(isinstance(item, dict) for item in history):
        raise HelixError("Invalid change manifest: history must be a list of objects.")
    return ChangeManifest(
        id=change_id,  # type: ignore[arg-type]
        title=title.strip(),
        track=track,
        author=author.strip(),
        created_at=created_at,
        baseline=clean_baseline,
        history=tuple(history),
        schema_version=SCHEMA_VERSION,
    )
