"""Project folders: <projects_dir>/<name>/project.json.

The folder name is the project id. project.json is written atomically
(tmp file + rename) so a crash never leaves a half-written project.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path

from ..errors import EngineError
from ..schemas import AnalysisState, Project, ProjectMetadata, ProjectSource, ProjectStatus

log = logging.getLogger(__name__)

PROJECT_FILE = "project.json"
ACTIVE_STATUSES = {ProjectStatus.downloading, ProjectStatus.processing}

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
MAX_NAME = 80


def sanitize_name(name: str) -> str:
    """Make a human title safe as a folder name on Windows and macOS (keeps Cyrillic)."""
    cleaned = _ILLEGAL.sub(" ", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    cleaned = cleaned[:MAX_NAME].rstrip(" .")
    if cleaned.split(".")[0].upper() in _RESERVED:
        cleaned += "_"
    return cleaned or "project"


def _migrate(data: dict) -> None:
    """Projects saved before "Fit (whole screen)" became the default keep their look: crop, and the
    old fixed blurred background (strongest blur, -0.08 brightness)."""
    comp = data.get("composition")
    if isinstance(comp, dict) and "fill" not in comp:
        comp.setdefault("fill", "crop")
        comp.setdefault("bg_blur", 100)
        comp.setdefault("bg_dim", 8)


class ProjectStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.interrupted_analyses: list[str] = []
        self.interrupted_sources: list[str] = []

    # --- paths -------------------------------------------------------------
    def project_dir(self, project_id: str) -> Path:
        if not project_id or project_id in (".", "..") or Path(project_id).name != project_id or "\\" in project_id:
            raise EngineError("project_not_found", f"Invalid project id: {project_id!r}", 404)
        return self.root / project_id

    @staticmethod
    def resolve(project: Project, path: str | None) -> Path | None:
        if not path:
            return None
        p = Path(path)
        return p if p.is_absolute() else Path(project.dir) / p

    @staticmethod
    def relativize(project: Project, path: Path) -> str:
        try:
            return path.relative_to(project.dir).as_posix()
        except ValueError:
            return str(path)

    # --- CRUD --------------------------------------------------------------
    def create(self, name: str, source: ProjectSource, metadata: ProjectMetadata) -> Project:
        self.root.mkdir(parents=True, exist_ok=True)
        base = sanitize_name(name)
        folder = self.root / base
        n = 2
        while folder.exists():
            folder = self.root / f"{base} ({n})"
            n += 1
        folder.mkdir(parents=True)
        now = time.time()
        project = Project(
            id=folder.name,
            name=name.strip() or folder.name,
            dir=str(folder),
            created_at=now,
            updated_at=now,
            status=ProjectStatus.created,
            source=source,
            metadata=metadata,
        )
        self.save(project, touch=False)
        log.info("project created: %s", folder)
        return project

    def save(self, project: Project, touch: bool = True) -> Project:
        if touch:
            project.updated_at = time.time()
        folder = self.project_dir(project.id)
        folder.mkdir(parents=True, exist_ok=True)
        data = project.model_dump(mode="json", exclude={"dir"})
        tmp = folder / (PROJECT_FILE + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, folder / PROJECT_FILE)
        return project

    def load(self, project_id: str) -> Project:
        folder = self.project_dir(project_id)
        file = folder / PROJECT_FILE
        if not file.is_file():
            raise EngineError("project_not_found", f"Project {project_id} not found", 404)
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            _migrate(data)
            return Project.model_validate({**data, "id": folder.name, "dir": str(folder)})
        except (ValueError, TypeError) as exc:
            raise EngineError("project_corrupted", f"Cannot read {file}: {exc}", 422) from exc

    def list(self) -> list[Project]:
        if not self.root.is_dir():
            return []
        projects = []
        for folder in self.root.iterdir():
            if not (folder / PROJECT_FILE).is_file():
                continue
            try:
                projects.append(self.load(folder.name))
            except EngineError as exc:
                log.warning("skipping project %s: %s", folder, exc.message)
        projects.sort(key=lambda p: p.updated_at, reverse=True)
        return projects

    def mark_interrupted(self) -> int:
        """On engine start no task is running, so 'downloading' means it was cut off.

        Fills `interrupted_sources` / `interrupted_analyses` oldest first, so the job queue resumes them
        in the order they were started."""
        count, sources, analyses = 0, [], []
        for project in self.list():
            changed = False
            if project.status in ACTIVE_STATUSES:
                sources.append((project.updated_at, project.id))  # updated when the download was started
                project.status = ProjectStatus.interrupted
                project.task_id = None
                changed = True
            if project.analysis is not None and project.analysis.status == AnalysisState.running:
                analyses.append((project.analysis.started_at or 0.0, project.id))  # closed mid-analysis: resumed on start
                project.analysis.status = AnalysisState.interrupted
                project.analysis.task_id = None
                changed = True
            if changed:
                self.save(project, touch=False)
                count += 1
        self.interrupted_sources = [pid for _, pid in sorted(sources)]
        self.interrupted_analyses = [pid for _, pid in sorted(analyses)]
        return count
