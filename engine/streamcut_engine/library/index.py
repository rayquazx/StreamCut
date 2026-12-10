"""Clip library index: SQLite + FTS5 in <data dir>/library.db (override: STREAMCUT_LIBRARY_DB).

The index is disposable: it is always rebuilt from the projects (project.json, analysis/scoring.json,
analysis/transcribe.json, export.json), so a broken or deleted file costs only a rebuild. It is brought up to
date lazily before each query: a project is re-read only when its fingerprint changed (updated_at — which
moves with every moment edit — plus the signatures of those files), so a search over a hundred projects
re-reads nothing in the common case.

Indexed: every moment (not only the selected ones), its title and the words spoken inside [start, end].
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ..detect.moments import MomentService
from ..models import data_dir
from ..projects import ProjectStore
from ..schemas import LibraryClip, LibraryFacet, LibraryPage, LibraryQuery, Project

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
SYNC_EVERY_S = 2.0          # several queries in a row (typing) re-scan the projects once
HIT_OPEN, HIT_CLOSE = "[[", "]]"
_TOKEN = re.compile(r"[\w']+", re.UNICODE)


def library_db() -> Path:
    env = os.environ.get("STREAMCUT_LIBRARY_DB")
    return Path(env) if env else data_dir() / "library.db"


def fts_query(text: str) -> str | None:
    """User text -> FTS5 query: every word must appear, each as a prefix ("смеш" finds "смешно")."""
    tokens = [t for t in _TOKEN.findall(text.lower()) if t.strip("'")]
    if not tokens:
        return None
    return " ".join(f'"{t.replace(chr(34), "")}"*' for t in tokens[:12])


def _sig(path: Path) -> list[float] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return [st.st_size, round(st.st_mtime, 3)]


def fingerprint(p: Project) -> str:
    folder = Path(p.dir)
    return json.dumps([
        SCHEMA_VERSION, p.updated_at,
        _sig(folder / "analysis" / "scoring.json"),
        _sig(folder / "analysis" / "transcribe.json"),
        _sig(folder / "export.json"),
    ])


def _words_between(segments: list[dict[str, Any]], start: float, end: float) -> str:
    out: list[str] = []
    for seg in segments:
        if seg.get("e", 0) < start or seg.get("s", 0) > end:
            continue
        words = seg.get("words") or []
        if words:
            out.extend(str(w.get("w", "")).strip() for w in words if start - 0.2 <= w.get("s", 0) <= end)
        else:
            out.append(str(seg.get("text", "")).strip())
    return " ".join(w for w in out if w)


class LibraryIndex:
    def __init__(self, store: ProjectStore, moments: MomentService, path: Path | None = None) -> None:
        self.store = store
        self.moments = moments
        self.path = path or library_db()
        self._lock = threading.Lock()  # one writer; SQLite serialises the rest
        self._synced_at = 0.0
        self._ready = False

    # --- connection ----------------------------------------------------------
    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            if not self._ready:
                self._init(conn)
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init(self, conn: sqlite3.Connection) -> None:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            conn.executescript("""
                DROP TABLE IF EXISTS projects; DROP TABLE IF EXISTS clips; DROP TABLE IF EXISTS clips_fts;
            """)
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS projects (
                project_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS clips (
                id INTEGER PRIMARY KEY, project_id TEXT NOT NULL, moment_id TEXT NOT NULL,
                title TEXT NOT NULL, category TEXT NOT NULL, score REAL NOT NULL,
                start REAL NOT NULL, "end" REAL NOT NULL, selected INTEGER NOT NULL,
                exported_file TEXT, streamer TEXT, platform TEXT, project_name TEXT NOT NULL,
                game TEXT, published_at REAL, created_at REAL NOT NULL, language TEXT,
                UNIQUE (project_id, moment_id));
            CREATE INDEX IF NOT EXISTS clips_project ON clips(project_id);
            CREATE VIRTUAL TABLE IF NOT EXISTS clips_fts USING fts5(
                title, transcript, tokenize = 'unicode61 remove_diacritics 2');
        """)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self._ready = True

    # --- sync ------------------------------------------------------------------
    def sync(self, force: bool = False) -> int:
        """Re-read the projects whose fingerprint changed; drop the deleted ones. Returns how many changed."""
        with self._lock:
            if not force and time.monotonic() - self._synced_at < SYNC_EVERY_S:
                return 0
            changed = 0
            try:
                projects = self.store.list()
            except OSError as exc:
                log.warning("library: cannot list projects: %s", exc)
                return 0
            with self._db() as conn:
                known = {r["project_id"]: r["fingerprint"] for r in conn.execute("SELECT * FROM projects")}
                alive = set()
                for p in projects:
                    alive.add(p.id)
                    fp = fingerprint(p)
                    if known.get(p.id) == fp and not force:
                        continue
                    try:
                        self._index_project(conn, p)
                    except Exception as exc:  # noqa: BLE001 - one broken project must not hide the others
                        log.warning("library: cannot index %s: %s", p.id, exc)
                        self._drop(conn, p.id)
                    conn.execute("INSERT OR REPLACE INTO projects VALUES (?, ?)", (p.id, fp))
                    changed += 1
                for pid in set(known) - alive:
                    self._drop(conn, pid)
                    conn.execute("DELETE FROM projects WHERE project_id = ?", (pid,))
                    changed += 1
            self._synced_at = time.monotonic()
            if changed:
                log.info("library: re-indexed %d project(s)", changed)
            return changed

    def rebuild(self) -> int:
        with self._lock:
            with self._db() as conn:
                conn.executescript("DELETE FROM projects; DELETE FROM clips; DELETE FROM clips_fts;")
            self._synced_at = 0.0
        return self.sync(force=True)

    @staticmethod
    def _drop(conn: sqlite3.Connection, pid: str) -> None:
        ids = [r[0] for r in conn.execute("SELECT id FROM clips WHERE project_id = ?", (pid,))]
        conn.executemany("DELETE FROM clips_fts WHERE rowid = ?", [(i,) for i in ids])
        conn.execute("DELETE FROM clips WHERE project_id = ?", (pid,))

    def _index_project(self, conn: sqlite3.Connection, p: Project) -> None:
        self._drop(conn, p.id)
        listing = self.moments.list(p.id)
        if not listing.ready:
            return
        folder = Path(p.dir)
        segments: list[dict[str, Any]] = []
        transcript = folder / "analysis" / "transcribe.json"
        if transcript.is_file():
            segments = json.loads(transcript.read_text(encoding="utf-8")).get("segments") or []
        exported: dict[str, str] = {}
        state = folder / "export.json"
        if state.is_file():
            try:
                for j in json.loads(state.read_text(encoding="utf-8")).get("jobs", []):
                    f = j.get("file")
                    if j.get("status") == "done" and f and Path(f).is_file():
                        exported.setdefault(j["moment_id"], f)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                log.warning("library: export state of %s unreadable: %s", p.id, exc)
        meta = p.metadata
        for m in listing.moments:
            cur = conn.execute(
                'INSERT INTO clips (project_id, moment_id, title, category, score, start, "end", selected, '
                "exported_file, streamer, platform, project_name, game, published_at, created_at, language) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (p.id, m.id, m.title, m.category.value if hasattr(m.category, "value") else str(m.category),
                 m.score, m.start, m.end, int(m.selected), exported.get(m.id), meta.channel,
                 p.source.platform.value if p.source.platform else None, p.name, meta.category,
                 meta.published_at, p.created_at, p.analysis.language if p.analysis else None),
            )
            conn.execute("INSERT INTO clips_fts (rowid, title, transcript) VALUES (?, ?, ?)",
                         (cur.lastrowid, m.title, _words_between(segments, m.start, m.end)))

    # --- query -----------------------------------------------------------------
    def search(self, q: LibraryQuery) -> LibraryPage:
        self.sync()
        where: list[str] = []
        args: list[Any] = []
        match = fts_query(q.q or "")
        join = ""
        snippet = "NULL"
        if match:
            join = "JOIN clips_fts ON clips_fts.rowid = c.id"
            where.append("clips_fts MATCH ?")
            args.append(match)
            snippet = f"snippet(clips_fts, 1, '{HIT_OPEN}', '{HIT_CLOSE}', '…', 14)"
        filters: list[str] = []
        fargs: list[Any] = []
        if q.streamer:
            filters.append("lower(c.streamer) = lower(?)")
            fargs.append(q.streamer)
        if q.category:
            filters.append("c.category = ?")
            fargs.append(q.category)
        if q.date_from is not None:
            filters.append("COALESCE(c.published_at, c.created_at) >= ?")
            fargs.append(q.date_from)
        if q.date_to is not None:
            filters.append("COALESCE(c.published_at, c.created_at) < ?")
            fargs.append(q.date_to)
        if q.selected:
            filters.append("c.selected = 1")
        if q.exported:
            filters.append("c.exported_file IS NOT NULL")
        if q.project_id:
            filters.append("c.project_id = ?")
            fargs.append(q.project_id)
        order = {
            "score": "c.score DESC",
            "date": "COALESCE(c.published_at, c.created_at) DESC, c.start",
            "relevance": "bm25(clips_fts)" if match else "c.score DESC",
        }[q.sort]
        all_where = " AND ".join(where + filters) or "1"
        with self._lock, self._db() as conn:
            base = f"FROM clips c {join} WHERE {all_where}"
            total = conn.execute(f"SELECT count(*) {base}", args + fargs).fetchone()[0]
            rows = conn.execute(
                f"SELECT c.*, {snippet} AS snippet {base} ORDER BY {order} LIMIT ? OFFSET ?",
                args + fargs + [q.limit, q.offset],
            ).fetchall()
            # facets: counts for the current text / date / flag filters, each ignoring its own value
            facets: dict[str, list[LibraryFacet]] = {}
            for col, own in (("streamer", "lower(c.streamer) = lower(?)"), ("category", "c.category = ?")):
                f_parts, f_args = [], []
                for part, val in zip(filters, _filter_args(filters, fargs)):
                    if part == own:
                        continue
                    f_parts.append(part)
                    f_args.extend(val)
                w = " AND ".join(where + f_parts) or "1"
                fbase = f"FROM clips c {join} WHERE {w}"
                facets[col] = [
                    LibraryFacet(value=r[0], count=r[1])
                    for r in conn.execute(
                        f"SELECT c.{col}, count(*) AS n {fbase} AND c.{col} IS NOT NULL GROUP BY c.{col} ORDER BY n DESC LIMIT 30",
                        args + f_args,
                    )
                ]
        items = [
            LibraryClip(
                project_id=r["project_id"], moment_id=r["moment_id"], title=r["title"], category=r["category"],
                score=r["score"], start=r["start"], end=r["end"], selected=bool(r["selected"]),
                exported_file=r["exported_file"], streamer=r["streamer"], platform=r["platform"],
                project_name=r["project_name"], game=r["game"], published_at=r["published_at"],
                created_at=r["created_at"], language=r["language"], snippet=r["snippet"],
            )
            for r in rows
        ]
        return LibraryPage(items=items, total=total, streamers=facets["streamer"], categories=facets["category"])


def _filter_args(filters: list[str], fargs: list[Any]) -> list[list[Any]]:
    """The arguments of each filter clause, in order (clauses without '?' take none)."""
    out: list[list[Any]] = []
    i = 0
    for part in filters:
        n = part.count("?")
        out.append(fargs[i:i + n])
        i += n
    return out
