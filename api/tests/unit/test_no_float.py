"""Invariant §4.1 / §26: no float in money code. Static scan of app/domain and app/agents."""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"


def _float_uses(path: Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    allowed = {i + 1 for i, line in enumerate(source.splitlines()) if "float-guard" in line}
    tree = ast.parse(source)
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            hits.append(f"{path.name}:{node.lineno} float literal {node.value}")
        if isinstance(node, ast.Name) and node.id == "float" and node.lineno not in allowed:
            hits.append(f"{path.name}:{node.lineno} uses float()")
    return hits


def test_domain_has_no_float() -> None:
    hits = [h for p in (APP / "domain").glob("*.py") for h in _float_uses(p)]
    assert hits == [], hits


def test_agents_have_no_float() -> None:
    hits = [h for p in (APP / "agents").glob("*.py") for h in _float_uses(p)]
    assert hits == [], hits
