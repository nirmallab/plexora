"""Plexora reads SCIMAP Pro through its public names only.

`scimappro.catalog` and `scimappro.evidence` are the two doors. An import of a
private AI module (`scimappro.ai._x`) anywhere in Plexora's own code ties the
notebook to SCIMAP Pro's layout again, so it fails here.
"""

from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _private(node):
    if isinstance(node, ast.ImportFrom) and node.module:
        if node.module.startswith("scimappro.ai._"):
            return node.module
        if node.module == "scimappro.ai":
            return next((f"scimappro.ai.{a.name}" for a in node.names if a.name.startswith("_")), None)
    if isinstance(node, ast.Import):
        return next((a.name for a in node.names if a.name.startswith("scimappro.ai._")), None)
    return None


def test_no_plexora_module_imports_a_private_scimappro_ai_module():
    found = []
    for path in sorted(ROOT.rglob("*.py")):
        parts = path.relative_to(ROOT).parts
        if "tests" in parts or "node_modules" in parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            name = _private(node)
            if name:
                found.append(f"{path.relative_to(ROOT)}:{node.lineno} {name}")
    assert not found, "\n".join(found)
