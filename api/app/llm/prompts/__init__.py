"""Versioned prompt files. Each ``*.md`` has YAML front matter with ``name`` and ``version``."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, StrictUndefined

PROMPT_DIR = Path(__file__).parent
_env = Environment(undefined=StrictUndefined, autoescape=False, keep_trailing_newline=True)  # noqa: S701


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    template: str

    def render(self, **variables: Any) -> str:
        return _env.from_string(self.template).render(**variables)


@lru_cache
def load_prompt(name: str) -> Prompt:
    text = (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")
    _, front, body = text.split("---", 2)
    meta = yaml.safe_load(front)
    return Prompt(name=meta["name"], version=str(meta["version"]), template=body.lstrip("\n"))


def prompt_versions() -> dict[str, str]:
    return {p.stem: load_prompt(p.stem).version for p in sorted(PROMPT_DIR.glob("*.md"))}
