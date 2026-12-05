"""Analysis configuration: engine/config/*.yaml + keyword lexicons.

Override the folder with STREAMCUT_CONFIG_DIR (tests, power users).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

CATEGORIES = ("funny", "rage", "sad", "hype", "wholesome")
LEXICON_KINDS = ("profanity", *CATEGORIES)
_WORD = re.compile(r"[\w']+", re.UNICODE)


def config_dir() -> Path:
    env = os.environ.get("STREAMCUT_CONFIG_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[2] / "config"


def load_yaml(name: str) -> dict[str, Any]:
    path = config_dir() / name
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping")
    return data


def stable_hash(value: Any) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def normalize(text: str) -> str:
    return text.lower().replace("ё", "е")


def tokenize(text: str) -> list[str]:
    return _WORD.findall(normalize(text))


@dataclass
class Lexicon:
    exact: set[str] = field(default_factory=set)
    prefixes: tuple[str, ...] = ()
    phrases: list[list[str]] = field(default_factory=list)

    @classmethod
    def parse(cls, text: str) -> Lexicon:
        exact: set[str] = set()
        prefixes: list[str] = []
        phrases: list[list[str]] = []
        for raw in text.splitlines():
            line = normalize(raw.strip())
            if not line or line.startswith("#"):
                continue
            if " " in line:
                phrases.append(line.split())
            elif line.endswith("*"):
                prefixes.append(line[:-1])
            else:
                exact.add(line)
        return cls(exact, tuple(prefixes), phrases)

    def matches(self, token: str) -> bool:
        return token in self.exact or (bool(self.prefixes) and token.startswith(self.prefixes))

    def match_positions(self, tokens: list[str]) -> list[int]:
        """Indexes of tokens that hit (a phrase hit is reported at its first token)."""
        hits = [i for i, tok in enumerate(tokens) if self.matches(tok)]
        for phrase in self.phrases:
            n = len(phrase)
            hits += [i for i in range(len(tokens) - n + 1) if tokens[i : i + n] == phrase]
        return sorted(set(hits))


@lru_cache(maxsize=4)
def _lexicons_cached(root: str) -> dict[str, dict[str, Lexicon]]:
    out: dict[str, dict[str, Lexicon]] = {}
    base = Path(root) / "lexicons"
    for lang_dir in sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
        out[lang_dir.name] = {
            kind: Lexicon.parse((lang_dir / f"{kind}.txt").read_text(encoding="utf-8"))
            for kind in LEXICON_KINDS
            if (lang_dir / f"{kind}.txt").is_file()
        }
    return out


def load_lexicons() -> dict[str, dict[str, Lexicon]]:
    return _lexicons_cached(str(config_dir()))


def merged_lexicons() -> dict[str, Lexicon]:
    """All languages merged per kind (streams mix RU and EN freely)."""
    merged: dict[str, Lexicon] = {kind: Lexicon() for kind in LEXICON_KINDS}
    for per_lang in load_lexicons().values():
        for kind, lex in per_lang.items():
            m = merged[kind]
            m.exact |= lex.exact
            m.prefixes = m.prefixes + lex.prefixes
            m.phrases = m.phrases + lex.phrases
    return merged


def lexicons_hash() -> str:
    base = config_dir() / "lexicons"
    files = sorted(base.rglob("*.txt")) if base.is_dir() else []
    return stable_hash([(str(p.relative_to(base)), p.read_text(encoding="utf-8")) for p in files])


def load_emotes() -> dict[str, set[str]]:
    data = load_yaml("emotes.yaml")
    return {cat: {str(e) for e in data.get(cat) or []} for cat in CATEGORIES}


def load_contextual_emotes() -> dict[str, set[str]]:
    """Emotes that count for a category only next to its other cues (💀 is funny only among KEKWs)."""
    data = load_yaml("emotes.yaml").get("contextual") or {}
    return {cat: {str(e) for e in data.get(cat) or []} for cat in CATEGORIES if data.get(cat)}


def emotes_hash() -> str:
    return stable_hash([sorted(map(sorted, load_emotes().values())),
                        sorted((k, sorted(v)) for k, v in load_contextual_emotes().items())])
