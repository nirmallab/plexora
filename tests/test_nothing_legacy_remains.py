"""Nothing of the retired research stack remains in Plexora (plan of 2026-12-30, stage M6).

    - No Plexora file imports SCIMAP Pro's research record, harness or MCP modules (`scimappro.ai._inquiry`,
      `_harness`, `_mcp`): the notebook and the engine read SCIMAP Pro through `scimappro.catalog` and
      `scimappro.evidence` only. Tests and tools count too; a deferred import is still an import.
    - No file names the BioCognia Intelligence app's modules or its product entry point.
    - The gateway tasks Plexora registers are its own.

The engine's own import boundary is held in `plexora/intelligence/tests/test_boundaries.py`. Fresh installs are
checked by `tools/fresh_install_check.sh`, which downloads and so is not run here.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {"node_modules", ".git", ".venv", "__pycache__", "build", "dist", ".mypy_cache", ".pytest_cache"}
RETIRED = re.compile(r"^scimappro\.ai\._(inquiry|harness|mcp)(\.|$)")
#: Files that still import a retired module, and why. Each goes with the module it reads; an entry nothing needs any
#: more fails the test, so the list only shrinks.
KNOWN = {
    "tools/bench_ptc.py": "benchmarks SCIMAP Pro's own harness (scripted calls); retires with the harness (M5)",
    "tools/bench_ptc_live.py": "the same benchmark through the gateway; retires with the harness (M5)",
}
#: The app's module names and its product entry point.
APP = re.compile(r"\b(biocognia_intelligence|plexora_intelligence|scimappro_intelligence)\b|biocognia\.products")
#: Text that may say these names: the running list of what is not built, and planning history.
APP_ALLOWED = ("docs/internal/",)
TEXT = {".py", ".toml", ".cfg", ".ini", ".sh", ".yaml", ".yml", ".json", ".md", ".txt", ".js", ".html"}


def _files(suffixes):
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT)
        if path.is_file() and path.suffix in suffixes and not SKIP_DIRS.intersection(rel.parts):
            yield rel.as_posix(), path


def _imported(path):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.lineno, node.module
            yield from ((node.lineno, f"{node.module}.{alias.name}") for alias in node.names)
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str) \
                and getattr(node.func, "attr", getattr(node.func, "id", "")) in ("import_module", "__import__",
                                                                                "importorskip"):
            yield node.lineno, node.args[0].value


def test_no_plexora_file_imports_the_retired_record_harness_or_mcp_modules():
    offenders, used = [], set()
    for rel, path in _files({".py"}):
        if rel == "tests/test_nothing_legacy_remains.py":
            continue
        for line, name in _imported(path):
            if RETIRED.match(name):
                if rel in KNOWN:
                    used.add(rel)
                else:
                    offenders.append(f"{rel}:{line} {name}")
    assert not offenders, "read SCIMAP Pro through scimappro.catalog or scimappro.evidence:\n" + "\n".join(offenders)
    assert not set(KNOWN) - used, f"no longer needed, take it off the list: {sorted(set(KNOWN) - used)}"


def test_no_file_names_the_apps_modules_or_its_entry_point():
    found = []
    for rel, path in _files(TEXT):
        if rel.startswith(APP_ALLOWED) or rel == "tests/test_nothing_legacy_remains.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        found += [f"{rel}:{n}" for n, line in enumerate(text.splitlines(), 1) if APP.search(line)]
    assert not found, found


def test_plexora_depends_on_no_part_of_the_app():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "biocognia-intelligence" not in pyproject and "biocognia_intelligence" not in pyproject


@pytest.mark.xfail(reason="uv.lock is regenerated at release, once the SCIMAP Pro version Plexora names is out",
                   strict=False)
def test_the_lock_holds_no_part_of_the_app():
    assert "biocognia-intelligence" not in (ROOT / "uv.lock").read_text(encoding="utf-8")


def test_the_gateway_tasks_plexora_registers_are_its_own():
    import yaml

    tasks = yaml.safe_load((ROOT / "plexora" / "ai" / "tasks.yaml").read_text(encoding="utf-8"))
    text = repr(tasks)
    assert "scimappro.chat." not in text and "scimappro.plan." not in text
