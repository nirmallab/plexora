"""Plexora reads SCIMAP Pro through its public names only.

`scimappro.catalog` and `scimappro.evidence` are the two doors. `scimappro.ai`
holds only older names kept for released Plexora, so any use of it in Plexora's
own code (an import, `sm.ai`, `getattr(sm, "ai")`) fails here.
"""

from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _old(node):
    if isinstance(node, ast.ImportFrom) and node.module:
        if node.module == "scimappro.ai" or node.module.startswith("scimappro.ai."):
            return node.module
        if node.module == "scimappro" and any(a.name == "ai" for a in node.names):
            return "scimappro.ai"
    if isinstance(node, ast.Import):
        return next((a.name for a in node.names if a.name == "scimappro.ai" or a.name.startswith("scimappro.ai.")),
                    None)
    if isinstance(node, ast.Attribute) and node.attr == "ai":
        owner = node.value
        if isinstance(owner, ast.Call):
            owner = owner.func
        if isinstance(owner, ast.Name) and owner.id in ("sm", "scimappro", "_sm"):
            return f"{owner.id}.ai"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("getattr", "hasattr"):
        args = node.args
        if len(args) >= 2 and isinstance(args[1], ast.Constant) and args[1].value == "ai" \
                and isinstance(args[0], ast.Name) and args[0].id in ("sm", "scimappro"):
            return f'{node.func.id}({args[0].id}, "ai")'
    return None


def test_no_plexora_module_uses_scimappro_ai():
    found = []
    for path in sorted(ROOT.rglob("*.py")):
        parts = path.relative_to(ROOT).parts
        if "node_modules" in parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            name = _old(node)
            if name:
                found.append(f"{path.relative_to(ROOT)}:{node.lineno} {name}")
    assert not found, "\n".join(found)
