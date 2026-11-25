"""Dump the OpenAPI contract: `python -m streamcut_engine.export_openapi <out.json>`."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .main import create_app


def build_openapi() -> dict[str, Any]:
    return create_app().openapi()


def render(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    text = render(build_openapi())
    if out is None:
        sys.stdout.write(text)
    else:
        out.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {out}")


if __name__ == "__main__":
    main()
