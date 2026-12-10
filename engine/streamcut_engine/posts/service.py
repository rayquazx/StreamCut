"""Per-clip publishing drafts: generate (model or templates), keep the user's edits, write <clip>.txt.

Drafts live in project.json -> clip_posts[moment][platform], apart from clip_edits so the editor's
saves never overwrite them. Until a clip is generated, GET returns fresh template drafts without
writing anything. The model's answer is cached by (prompt version, model, language, clip text) in
analysis/posts_llm.json, so regenerating the same clip is instant.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..analysis.cache import write_json_atomic
from ..analysis.config import stable_hash
from ..detect.llm_detector import _readable, clean_title
from ..detect.moments import MomentService
from ..editor.service import EditorService
from ..errors import EngineError
from ..llm import JsonClient
from ..projects import ProjectStore
from ..subtitles.cues import clip_words
from ..schemas.posts import POST_PLATFORMS, ClipPosts, PostDraft, PostPut, PostsGenerate
from . import rules
from .prompt import POSTS_PROMPT_VERSION, SCHEMA, system_message, user_message

log = logging.getLogger(__name__)

CACHE_FILE = "posts_llm.json"
CAPTION_MAX_CHARS = 300
_HASHTAG = re.compile(r"#\w*")


def clean_base(raw: dict[str, Any], ctx: rules.PostContext) -> rules.Base:
    """The model's JSON -> a usable draft; ValueError when there is nothing usable (then: templates)."""
    title = clean_title(str(raw.get("title", "")), ctx.language)
    caption = _readable(rules.cut(_HASHTAG.sub(" ", str(raw.get("caption", ""))).strip("\"«» "), CAPTION_MAX_CHARS),
                        ctx.language)
    tags_raw = raw.get("hashtags") or []
    if isinstance(tags_raw, str):
        tags_raw = tags_raw.replace(",", " ").split()
    tags = [t for t in (rules.norm_tag(str(x)) for x in tags_raw[:12]) if t and _readable(t, ctx.language)]
    if not title:
        raise ValueError("empty title")
    return rules.Base(title=title, caption=caption or title, tags=tags)


class PostsService:
    def __init__(self, store: ProjectStore, moments: MomentService, editor: EditorService,
                 client: Callable[[], JsonClient | None] = lambda: None) -> None:
        self.store = store
        self.moments = moments
        self.editor = editor
        self.client = client  # blocking probe: None = templates only
        self._lock = threading.Lock()

    # --- context ---------------------------------------------------------------------
    def context(self, project_id: str, moment_id: str) -> rules.PostContext:
        p = self.store.load(project_id)
        m = next((x for x in self.moments.list(project_id).moments if x.id == moment_id), None)
        if m is None:
            raise EngineError("moment_not_found", f"Moment {moment_id} not found", 404)
        edit = p.clip_edits.get(moment_id)
        words = [w.w for w in clip_words(self.editor._transcript(p) or [], m.start, m.end)]
        category = m.category.value if hasattr(m.category, "value") else str(m.category)
        return rules.PostContext(
            moment_id=moment_id, title=(edit.hook_text if edit and edit.hook_text else m.title) or "",
            category=category, language=self.language(p),
            streamer=p.metadata.channel, game=p.metadata.category, transcript=" ".join(x for x in words if x),
        )

    @staticmethod
    def language(p: Any) -> str | None:
        """The clip's language: the analysis result, else what the transcript says."""
        if p.analysis and p.analysis.language:
            return p.analysis.language
        path = Path(p.dir) / "analysis" / "transcribe.json"
        try:
            return json.loads(path.read_text(encoding="utf-8")).get("language") if path.is_file() else None
        except (OSError, ValueError):
            return None

    # --- views -----------------------------------------------------------------------
    def _view(self, project_id: str, moment_id: str, ctx: rules.PostContext | None = None,
              llm_error: str | None = None) -> ClipPosts:
        p = self.store.load(project_id)
        saved = p.clip_posts.get(moment_id) or {}
        cfg = rules.config()
        posts: dict[str, PostDraft] = {}
        base: rules.Base | None = None
        for platform in POST_PLATFORMS:
            if platform in saved:
                posts[platform] = saved[platform]
                continue
            ctx = ctx or self.context(project_id, moment_id)
            base = base or rules.base_from_rules(ctx, cfg)
            posts[platform] = rules.shape(base, ctx, platform, "rules", cfg)
        return ClipPosts(
            moment_id=moment_id, language=self.language(p), posts=posts,
            texts={k: rules.text_of(v) for k, v in posts.items()},
            limits={k: rules.limits(k, cfg) for k in POST_PLATFORMS},
            saved=bool(saved), llm_used=any(v.source == "llm" for v in posts.values()), llm_error=llm_error,
        )

    def get(self, project_id: str, moment_id: str) -> ClipPosts:
        return self._view(project_id, moment_id)

    def draft_for(self, project_id: str, moment_id: str, platform: str) -> PostDraft:
        """The draft export writes next to the file (saved one, else the templates)."""
        platform = platform if platform in POST_PLATFORMS else "tiktok"
        return self._view(project_id, moment_id).posts[platform]

    # --- generation ------------------------------------------------------------------
    def _cache_path(self, project_id: str) -> Path:
        return Path(self.store.load(project_id).dir) / "analysis" / CACHE_FILE

    def _read_cache(self, path: Path) -> dict[str, Any]:
        try:
            return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, ValueError) as exc:
            log.warning("posts cache unreadable: %s", exc)
            return {}

    def _from_model(self, project_id: str, ctx: rules.PostContext, client: JsonClient) -> rules.Base:
        key = stable_hash([POSTS_PROMPT_VERSION, client.name, client.model, rules.lang_of(ctx.language),
                           ctx.category, ctx.title, ctx.streamer, ctx.game, ctx.transcript])
        path = self._cache_path(project_id)
        cache = self._read_cache(path)
        raw = cache.get(key)
        if raw is None:
            raw = client.complete_json(system_message(ctx), user_message(ctx), SCHEMA)
        base = clean_base(raw, ctx)  # ValueError: unusable answer, not cached
        if key not in cache:
            cache[key] = raw
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(path, cache)
        return base

    def generate(self, project_id: str, moment_id: str, req: PostsGenerate) -> ClipPosts:
        """New drafts for the platforms asked; drafts the user edited stay unless `force`."""
        ctx = self.context(project_id, moment_id)
        base: rules.Base | None = None
        source = "rules"
        llm_error: str | None = None
        client = self.client() if req.use_llm else None
        if req.use_llm and client is None:
            llm_error = "llm_unavailable"
        if client is not None:
            try:
                base, source = self._from_model(project_id, ctx, client), "llm"
            except EngineError as exc:
                llm_error = exc.code
                log.warning("posts for %s/%s: model failed (%s), using templates", project_id, moment_id, exc.message)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                llm_error = "llm_failed"
                log.warning("posts for %s/%s: model answer unusable (%s), using templates", project_id, moment_id, exc)
        cfg = rules.config()
        base = base or rules.base_from_rules(ctx, cfg)
        platforms = req.platforms or list(POST_PLATFORMS)
        with self._lock:
            p = self.store.load(project_id)
            drafts = dict(p.clip_posts.get(moment_id) or {})
            for platform in platforms:
                old = drafts.get(platform)
                if old is not None and old.edited and not req.force:
                    continue
                drafts[platform] = rules.shape(base, ctx, platform, source, cfg)
            p.clip_posts[moment_id] = drafts
            self.store.save(p)
        return self._view(project_id, moment_id, ctx, llm_error)

    def put(self, project_id: str, moment_id: str, platform: str, body: PostPut) -> ClipPosts:
        if platform not in POST_PLATFORMS:
            raise EngineError("invalid_platform", f"Unknown platform {platform}", 400)
        current = self.get(project_id, moment_id)  # validates the moment; fills the other platforms
        tags = list(dict.fromkeys(t for t in (rules.norm_tag(x) for x in body.hashtags) if t))
        draft = PostDraft(title=body.title.strip(), caption=body.caption.strip(), hashtags=tags, edited=True,
                          source=current.posts[platform].source)
        with self._lock:
            p = self.store.load(project_id)
            drafts = dict(p.clip_posts.get(moment_id) or {})
            for k, v in current.posts.items():
                drafts.setdefault(k, v)  # the shown template drafts become saved ones
            drafts[platform] = draft
            p.clip_posts[moment_id] = drafts
            self.store.save(p)
        return self.get(project_id, moment_id)

    # --- export ----------------------------------------------------------------------
    def write_txt(self, project_id: str, moment_id: str, platform: str, clip_file: Path) -> str | None:
        """<clip>.txt next to the exported file (atomic)."""
        text = rules.text_of(self.draft_for(project_id, moment_id, platform))
        if not text.strip():
            return None
        out = clip_file.with_suffix(".txt")
        tmp = out.with_name(out.stem + ".part.txt")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(out)
        return str(out)

