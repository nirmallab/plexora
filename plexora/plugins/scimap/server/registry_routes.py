"""What the notebook can do, for the page: the same registry the assistant reads (registry.py).

    GET /api/registry                          every tool's record
    GET /api/registry/search?q=&limit=         the tools and SCIMAP Pro functions that answer words, best first
    GET /api/registry/functions?notebook=      SCIMAP Pro's functions without a tool of their own, for the picker
"""

from __future__ import annotations

from flask import request

from plexora.plugins.scimap.server import functionstep, registry, store
from plexora.plugins.scimap.server.routes import _guarded, _ok, scimap_bp


@scimap_bp.route("/api/registry", methods=["GET"])
@_guarded
def registry_all():
    return _ok(tools=registry.capabilities_json())


@scimap_bp.route("/api/registry/search", methods=["GET"])
@_guarded
def registry_search():
    limit = min(20, max(1, request.args.get("limit", 6, type=int) or 6))
    return _ok(found=registry.search(request.args.get("q", "")[:400], limit=limit))


@scimap_bp.route("/api/registry/functions", methods=["GET"])
@_guarded
def registry_functions():
    notebook_id = request.args.get("notebook")
    work = store.load(notebook_id).get("working") if notebook_id and store.exists(notebook_id) else None
    return _ok(functions=functionstep.listing(work))
