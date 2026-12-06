"""The classifier prompt (versioned: a change re-classifies cached candidates)."""

from __future__ import annotations

import json
from typing import Any

PROMPT_VERSION = 3  # 2: answer language named (qwen2.5:7b drifted into Chinese); 3: stricter hook_title
OUT_CATEGORIES = ("funny", "rage", "sad", "hype", "wholesome", "none")
LANGUAGES = {"ru": "Russian", "en": "English"}
TITLE_MAX_CHARS = 60

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": list(OUT_CATEGORIES)},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "reasoning": {"type": "string"},
        "start": {"type": "number"},
        "end": {"type": "number"},
        "hook_title": {"type": "string"},
        "virality_score": {"type": "integer", "minimum": 0, "maximum": 100},
    },
    "required": ["category", "confidence", "reasoning", "start", "end", "hook_title", "virality_score"],
    "additionalProperties": False,
}

SYSTEM = """You label moments from a livestream VOD for short vertical clips (TikTok / Reels / Shorts).
You get one candidate moment: the streamer's speech with timestamps, a summary of the Twitch chat, sound
events detected in the audio, and scores from simple rules. All times are seconds from the start of this
excerpt. Decide what kind of moment it is and where the clip should start and end.

Categories:
- funny: the streamer or chat is genuinely laughing at something (a joke, an absurd fail, a funny reaction)
- rage: anger, frustration, tilt, shouting, swearing at the game or someone
- sad: loss, disappointment, a sad story, a character or the streamer's run dying, "F" / RIP moments
- hype: a clutch play, a win, an amazing moment, chat spamming Pog / GG / W
- wholesome: warmth, kindness, thanks, love, a touching moment
- none: nothing clip-worthy happens (talking about plans, reading chat, menus, filler)

Rules:
1. Death, losing or failing in a game is sad or rage by default. Call it funny ONLY with clear laughter
   evidence: the streamer laughing in the audio (laughter events) AND laughing emotes in chat
   (KEKW, LUL, OMEGALUL, "ахах", ")))") AND joking words. A chat full of "F", "RIP", "Sadge" is not
   laughter, even when the chat is very fast.
2. When the evidence disagrees (e.g. laughing chat but an angry streamer), say so in the reasoning and
   lower the confidence.
3. The clip must start before the setup (what led to the moment) and end after the reaction. Keep it
   between 15 and 90 seconds. Use the transcript timestamps; start at the beginning of a sentence and end
   after a finished sentence.
4. Confidence is 0..1: how sure you are about the category given the evidence. Below 0.5 means unsure.
5. virality_score 0..100: how well this would do as a standalone short (0 = boring, 100 = must post).
6. reasoning: one or two short sentences that cite the evidence (e.g. "chat spams F, streamer sighs").
   Write reasoning and hook_title in the language of the transcript.
7. hook_title: a short catchy title for the clip in plain words, at most 60 characters. No hashtags (#),
   at most one emoji.
Answer with the JSON object only."""


def user_message(package: dict[str, Any], examples: list[dict[str, Any]] | None = None,
                 language: str | None = None) -> str:
    parts: list[str] = []
    if examples:
        parts.append("Corrections this streamer's editor made earlier (follow their judgement):")
        for ex in examples:
            parts.append("- " + json.dumps(ex, ensure_ascii=False))
        parts.append("")
    parts.append("Candidate moment:")
    parts.append(json.dumps(package, ensure_ascii=False, indent=1))
    parts.append("")
    parts.append("hook_title: plain words, no hashtags, at most one emoji.")
    if language in LANGUAGES:
        parts.append(f"Write reasoning and hook_title in {LANGUAGES[language]} only.")
    return "\n".join(parts)
