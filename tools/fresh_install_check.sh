#!/usr/bin/env bash
# Fresh installs, stage M6 of the intelligence plan (2026-12-30): Plexora alone, SCIMAP Pro alone, and both, each in
# a new environment, from the local clones. Each install must import, start its command line, pass `pip check`, and
# hold nothing of the retired BioCognia Intelligence app.
#
#   tools/fresh_install_check.sh [plexora clone] [scimappro clone]
#
# Defaults: this clone, and ../scimappro beside it. Needs `uv` and the network (dependencies download), so it is not
# part of the test suite. SCIMAP Pro is installed from its source (a wheel build compiles for about 15 minutes; set
# SCIMAPPRO_WHEEL to a built wheel to install that instead). Exit 0 when every check passes.
#
# "Plexora alone" resolves SCIMAP Pro from the index, at the version Plexora's pyproject names; until that release is
# out, that install fails and says so.
set -euo pipefail

PLEXORA="$(cd "${1:-$(dirname "$0")/..}" && pwd)"
SCIMAPPRO="$(cd "${2:-$PLEXORA/../scimappro}" && pwd)"
SCIMAPPRO_SPEC="${SCIMAPPRO_WHEEL:-$SCIMAPPRO}"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/fresh-install.XXXXXX")"
PY="${PYTHON:-3.13}"
failed=0

check() {
  local name="$1" venv="$WORK/$1"; shift
  echo "== $name"
  uv venv -q --python "$PY" "$venv"
  if ! uv pip install -q --python "$venv/bin/python" "$@"; then
    echo "FAIL $name: install"; failed=1; return
  fi
  "$venv/bin/python" - <<'EOF' || { echo "FAIL $name: imports"; failed=1; }
import importlib, importlib.metadata as md, importlib.util, sys
retired = ("biocognia_intelligence", "plexora_intelligence", "scimappro_intelligence")
left = [m for m in retired if importlib.util.find_spec(m) is not None]
assert not left, f"the app is installed: {left}"
names = {d.metadata["Name"].lower() for d in md.distributions()}
assert "biocognia-intelligence" not in names, "biocognia-intelligence came with the install"
products = [e for e in md.entry_points(group="biocognia.products")]
assert not products, f"product entry points remain: {products}"
for module in ("plexora", "plexora.intelligence", "scimappro", "scimappro.catalog", "scimappro.evidence"):
    if importlib.util.find_spec(module.split(".")[0]) is not None:
        importlib.import_module(module)
        print("imports", module)
if importlib.util.find_spec("scimappro") is not None:
    from scimappro import catalog, evidence
    evidence.verdict.familyAdjust({"a": 0.01, "b": 0.04})
    catalog.ontology.seed()
EOF
  for command in plexora scimappro; do
    if [ -x "$venv/bin/$command" ]; then
      "$venv/bin/$command" --help >/dev/null 2>&1 || { echo "FAIL $name: $command --help"; failed=1; }
    fi
  done
  uv pip check -q --python "$venv/bin/python" || { echo "FAIL $name: pip check"; failed=1; }
}

check plexora-alone "$PLEXORA"
check scimappro-alone "$SCIMAPPRO_SPEC[ai,bridge,search]"
check both "$PLEXORA" "$SCIMAPPRO_SPEC[ai,bridge,search]"

rm -rf "$WORK"
if [ "$failed" -ne 0 ]; then
  echo "fresh installs: FAILED"; exit 1
fi
echo "fresh installs: all passed"
