"""Prompt for the local model: one platform-neutral title / caption / hashtags per clip.

Per-platform limits and platform tags are applied afterwards by rules.shape, so a small model only
has to write three short things in the clip's language.
"""

from __future__ import annotations

from typing import Any

from .rules import PostContext, lang_of

POSTS_PROMPT_VERSION = 1
TRANSCRIPT_MAX_CHARS = 1500

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "caption": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "caption", "hashtags"],
}

SYSTEM = {
    "ru": (
        "Ты пишешь подписи к коротким клипам со стримов для TikTok, YouTube Shorts и Reels. "
        "Пиши только по-русски, живо и без кликбейта, не выдумывай того, чего нет в расшифровке. "
        "Ответ — JSON: title (цепляющий заголовок до 70 символов, без хэштегов, не больше одного эмодзи), "
        "caption (1–2 коротких предложения, без хэштегов), hashtags (5–8 тематических хэштегов без '#', "
        "по-русски или общепринятые латиницей)."
    ),
    "en": (
        "You write captions for short stream clips on TikTok, YouTube Shorts and Reels. "
        "Write in English, lively and without clickbait; do not invent anything that is not in the transcript. "
        "Answer as JSON: title (a catchy title up to 70 characters, no hashtags, at most one emoji), "
        "caption (1-2 short sentences, no hashtags), hashtags (5-8 topical hashtags without '#')."
    ),
}

CATEGORY_WORDS = {
    "ru": {"funny": "смешной", "rage": "рейдж (злость)", "sad": "грустный", "hype": "хайп (эпичный)", "wholesome": "тёплый"},
    "en": {"funny": "funny", "rage": "rage", "sad": "sad", "hype": "hype (epic)", "wholesome": "wholesome"},
}


def system_message(ctx: PostContext) -> str:
    return SYSTEM[lang_of(ctx.language)]


def user_message(ctx: PostContext) -> str:
    lang = lang_of(ctx.language)
    text = " ".join(ctx.transcript.split())[:TRANSCRIPT_MAX_CHARS] or "—"
    mood = CATEGORY_WORDS[lang].get(ctx.category, ctx.category)
    if lang == "ru":
        lines = [f"Момент: {mood}", f"Рабочее название: {ctx.title}"]
        if ctx.streamer:
            lines.append(f"Стример: {ctx.streamer}")
        if ctx.game:
            lines.append(f"Игра: {ctx.game}")
        lines.append(f"Расшифровка клипа: {text}")
    else:
        lines = [f"Moment: {mood}", f"Working title: {ctx.title}"]
        if ctx.streamer:
            lines.append(f"Streamer: {ctx.streamer}")
        if ctx.game:
            lines.append(f"Game: {ctx.game}")
        lines.append(f"Clip transcript: {text}")
    return "\n".join(lines)
