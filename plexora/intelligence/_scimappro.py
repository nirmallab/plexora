"""The one place the engine reaches into SCIMAP Pro.

SCIMAP Pro computes; the engine reasons about what it computed. Everything
the engine needs from it is named here, so the rest of the package never
imports `scimappro` itself and a change of SCIMAP Pro's module names is a
change to this file alone. Names resolve on first use: importing the engine
does not import SCIMAP Pro.

    catalog    function records, search, test contracts
    results    what a finished run read, wrote and measured
    evidence   judging one declared test from its results
    ontology   the shipped marker and lineage seed
"""

from __future__ import annotations

import importlib

#: name -> (module, attribute or None for the module itself)
_WHERE = {
    "_registry": ("scimappro.catalog", "registry"),
    "_contracts": ("scimappro.catalog", "contracts"),
    "_search": ("scimappro.catalog", "search"),
    "_scope": ("scimappro.catalog", "scope"),
    "_lineage": ("scimappro.catalog", "lineage"),
    "_results": ("scimappro.catalog", "results"),
    "_inspect": ("scimappro.catalog", "inspect"),
    "_context": ("scimappro.catalog", "context"),
    "_facts": ("scimappro.catalog", "facts"),
    "_plans": ("scimappro.catalog", "plans"),
    "_planning": ("scimappro.catalog", "planning"),
    "_skills": ("scimappro.catalog", "skills"),
    "verdict": ("scimappro.evidence", "verdict"),
    "readSamples": ("scimappro.catalog.samples", "readSamples"),
    "fold": ("scimappro.catalog.ontology", "fold"),
    "CELL_ONTOLOGY": ("scimappro.catalog.ontology", "CELL_ONTOLOGY"),
    "KINDS": ("scimappro.catalog.ontology", "KINDS"),
    "entries": ("scimappro.catalog.ontology", "entries"),
    "seed": ("scimappro.catalog.ontology", "seed"),
    "seedRows": ("scimappro.catalog.ontology", "seedRows"),
}

#: The only modules named above: SCIMAP Pro's two public doors (a test holds it).
PUBLIC = ("scimappro.catalog", "scimappro.evidence")


def __getattr__(name):
    try:
        module, attribute = _WHERE[name]
    except KeyError:
        raise AttributeError(name) from None
    found = importlib.import_module(module)
    return found if attribute is None else getattr(found, attribute)


def available() -> bool:
    """Whether SCIMAP Pro is installed at all."""
    try:
        importlib.import_module("scimappro")
    except Exception:  # noqa: BLE001 -- a broken install is an absent one here
        return False
    return True
