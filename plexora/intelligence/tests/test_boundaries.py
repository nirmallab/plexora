"""The engine is headless and reaches SCIMAP Pro through one file: every import statement of the package, those inside
functions included, read from the source."""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
ROOT = PACKAGE.parents[1]
PAGE = ("flask", "plexora.server", "plexora.plugins")


def modules():
    found = [path for path in sorted(PACKAGE.rglob("*.py"))
             if "tests" not in path.relative_to(PACKAGE).parts]
    assert PACKAGE / "_scimappro.py" in found and len(found) > 20
    return found


def imported(path):
    """`(line, dotted name)` of everything `path` imports, relative imports made absolute. `from a import b` is both `a`
    and `a.b`, as `b` may be a module; a constant name given to `import_module` or `__import__` counts too."""
    package = path.relative_to(ROOT).parent.parts
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            parent = package[:len(package) - node.level + 1] if node.level else ()
            base = ".".join([*parent, *([node.module] if node.module else [])])
            yield node.lineno, base
            for alias in node.names:
                yield node.lineno, f"{base}.{alias.name}"
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) \
                and getattr(node.func, "attr", getattr(node.func, "id", "")) in ("import_module", "__import__"):
            yield node.lineno, str(node.args[0].value)


def within(name, roots):
    return any(name == root or name.startswith(root + ".") for root in roots)


def breaches(paths, roots):
    return sorted({f"{path.relative_to(ROOT)}:{line} imports {name}" for path in paths
                   for line, name in imported(path) if within(name, roots)})


def test_nothing_imports_the_page_a_route_or_a_plugin():
    assert breaches(modules(), PAGE) == []


def test_only_the_seam_imports_scimappro():
    assert breaches([p for p in modules() if p != PACKAGE / "_scimappro.py"], ("scimappro",)) == []


def test_the_seam_names_only_scimappros_public_doors():
    from plexora.intelligence import _scimappro

    assert {module for module, _ in _scimappro._WHERE.values()} - set(_scimappro.PUBLIC) == {
        "scimappro.catalog.ontology", "scimappro.catalog.samples"}
    assert all(within(module, _scimappro.PUBLIC) for module, _ in _scimappro._WHERE.values())


def test_importing_the_engine_and_its_record_does_not_load_scimappro():
    import subprocess
    import sys

    code = ("import sys\n"
            "import plexora.intelligence.record.identify, plexora.intelligence.record.mapping\n"
            "import plexora.intelligence.record.planner, plexora.intelligence.record.journal\n"
            "import plexora.intelligence.context.cards, plexora.intelligence.profile.retrieve\n"
            "print(sorted(m for m in sys.modules if m == 'scimappro' or m.startswith('scimappro.')))\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, check=True)
    assert out.stdout.strip() == "[]", out.stdout + out.stderr
