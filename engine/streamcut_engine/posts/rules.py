"""Rule-based drafts and the per-platform shaping shared with the model's drafts (config/posts.yaml)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..analysis.config import load_yaml
from ..schemas.posts import PostDraft, PostLimits

POSTS_FILE = "posts.yaml"
_TAG_JUNK = re.compile(r"[^\w]+", re.UNICODE)
_VAR = re.compile(r"\{(\w+)\}")
TAG_MAX_CHARS = 40


@dataclass
class PostContext:
    moment_id: str
    title: str
    category: str
    language: str | None
    streamer: str | None = None
    game: str | None = None
    transcript: str = ""


@dataclass
class Base:
    """Platform-neutral draft: from the model or from the templates."""

    title: str
    caption: str
    tags: list[str] = field(default_factory=list)


def config() -> dict[str, Any]:
    return load_yaml(POSTS_FILE)


def lang_of(language: str | None) -> str:
    """Templates exist for ru and en; other languages get the English ones."""
    return "ru" if (language or "").lower().startswith("ru") else "en"


def norm_tag(tag: str) -> str:
    """'#Counter-Strike 2' -> 'CounterStrike2' (letters, digits and _ only)."""
    return _TAG_JUNK.sub("", tag.lstrip("#").strip())[:TAG_MAX_CHARS]


def limits(platform: str, cfg: dict[str, Any] | None = None) -> PostLimits:
    p = ((cfg or config()).get("platforms") or {}).get(platform) or {}
    return PostLimits(has_title=bool(p.get("has_title", False)), title_max=int(p.get("title_max", 0)),
                      caption_max=int(p.get("caption_max", 2200)), hashtags_max=int(p.get("hashtags", 5)))


def _fill(template: str, values: dict[str, str]) -> str | None:
    """The template with its variables, or None when one of them is empty."""
    names = _VAR.findall(template)
    if any(not values.get(n) for n in names):
        return None
    return _VAR.sub(lambda m: values[m.group(1)], template)


def _pick(items: list[str], key: str) -> int:
    """A stable choice per clip (the same clip always gets the same template)."""
    return sum(map(ord, key)) % len(items) if items else 0


def cut(text: str, limit: int) -> str:
    """At most `limit` characters, cut on a word boundary."""
    text = " ".join(text.split())
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit + 1].rsplit(" ", 1)[0].rstrip(",.;:—- ") or text[:limit]


def base_from_rules(ctx: PostContext, cfg: dict[str, Any] | None = None) -> Base:
    cfg = cfg or config()
    lang = lang_of(ctx.language)
    by_lang = ((cfg.get("categories") or {}).get(ctx.category) or {}).get(lang) or {}
    values = {"title": ctx.title.strip(), "streamer": (ctx.streamer or "").strip(), "game": (ctx.game or "").strip()}
    templates = list(by_lang.get("captions") or ["{title}"])
    start = _pick(templates, ctx.moment_id)
    caption = next((c for i in range(len(templates)) if (c := _fill(templates[(start + i) % len(templates)], values))),
                   values["title"])
    return Base(title=values["title"], caption=caption, tags=list(by_lang.get("tags") or []))


def shape(base: Base, ctx: PostContext, platform: str, source: str, cfg: dict[str, Any] | None = None) -> PostDraft:
    """A platform's draft: its title / caption limits, topical tags + game + streamer + the platform's own tags."""
    cfg = cfg or config()
    lim = limits(platform, cfg)
    lang = lang_of(ctx.language)
    caption = base.caption.strip()
    if lim.has_title and ctx.game:
        line = ((cfg.get("game_line") or {}).get(lang) or "").replace("{game}", ctx.game)
        if line and ctx.game.lower() not in caption.lower():
            caption = f"{caption}\n{line}" if caption else line
    own = list((((cfg.get("platforms") or {}).get(platform) or {}).get("tags") or {}).get(lang) or [])
    topical = [*base.tags, ctx.game or "", ctx.streamer or ""]
    tags: list[str] = []
    seen: set[str] = set()
    room = max(0, lim.hashtags_max - len(own))
    for group, cap in ((topical, room), (own, lim.hashtags_max)):
        taken = 0
        for t in group:
            n = norm_tag(t)
            if not n or n.lower() in seen or taken >= cap or len(tags) >= lim.hashtags_max:
                continue
            seen.add(n.lower())
            tags.append(n)
            taken += 1
    # cut() also folds newlines, so a two-line caption (with the game line) is only trimmed
    capped = caption[:lim.caption_max].rstrip() if "\n" in caption else cut(caption, lim.caption_max)
    return PostDraft(title=cut(base.title, lim.title_max) if lim.has_title else "", caption=capped,
                     hashtags=tags, source=source)  # type: ignore[arg-type]


def text_of(draft: PostDraft) -> str:
    """What gets pasted / written to <clip>.txt: title, caption, hashtags."""
    parts = [draft.title.strip(), draft.caption.strip(), " ".join(f"#{t}" for t in draft.hashtags if t)]
    return "\n\n".join(p for p in parts if p) + "\n"
