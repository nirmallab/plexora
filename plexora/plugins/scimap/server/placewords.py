"""Where cells are, in words, in or around a region outlined before: "inside Tumor nest", "Treg deep in Tumor nest", "at the
edge of the vessel", "inside Tumor nest, more than 40 µm from its edge".

    zone(phrase, region_of)      what a phrase says, or None: `{which, region, side, edge, far}`

`region_of(name)` says whether a region of that name was drawn. `cellsets.column_of` makes the column. "Are Tregs closer to
CD8 T cells at the tumor's edge than deep in it" took twelve steps and compared the edge with the stroma (2026-12-30): the
edge could be named and the inside could not.
"""

from __future__ import annotations

import re

#: How deep an edge is when nobody says (the depth is told with the result).
EDGE = "25 µm"
_LEN = r"\d+(?:\.\d+)?\s*(?:µm|μm|um|microns?|micrometers?|px|pixels?)"
_BORDER = r"(?:edge|border|boundary|margin|rim)s?"
_IN, _OUT = r"(?:inside(?:\s+of)?|in|within)", r"outside(?:\s+of)?"
_MORE = r"(?:deeper|farther|further|more|over|beyond|>)(?:\s+away)?(?:\s+than)?"
_WHICH = r"(?:(?P<which>.+?)\s+)?(?:(?:that|which)\s+)?(?:(?:is|are|lie|lies|sit|sits|lying|sitting|found)\s+)?"
_AND = r"\s*,?\s*(?:and\s+|but\s+)?(?:at\s+)?"
#: `(pattern, side, at the edge or away from it)`, the most telling first.
_SAID = tuple((re.compile(rf"\s*{_WHICH}{p}\s*", re.I), side, edge) for p, side, edge in (
    (rf"{_IN}\s+(?P<of>.+?){_AND}{_MORE}\s+(?P<far>{_LEN})\s+(?:away\s+)?from\s+(?:its|the|their)\s+{_BORDER}(?:\s+of\s+it)?", "in", "away"),
    (rf"{_IN}\s+(?P<of>.+?){_AND}(?:within|closer\s+than|less\s+than|<)\s*(?P<far>{_LEN})\s+(?:of|from|to)\s+(?:its|the|their)\s+{_BORDER}(?:\s+of\s+it)?", "in", "near"),
    (rf"{_OUT}\s+(?P<of>.+?){_AND}{_MORE}\s+(?P<far>{_LEN})\s+(?:away\s+)?from\s+(?:it|its\s+{_BORDER}|the\s+{_BORDER})", "out", "away"),
    (rf"{_OUT}\s+(?P<of>.+?){_AND}(?:within|closer\s+than|less\s+than|<)\s*(?P<far>{_LEN})\s+(?:of|from|to)\s+(?:it|its\s+{_BORDER}|the\s+{_BORDER})", "out", "near"),
    (rf"{_MORE}\s+(?P<far>{_LEN})\s+(?:deep\s+)?(?:inside|into|in)\s+(?:the\s+{_BORDER}\s+of\s+)?(?P<of>.+?)", "in", "away"),
    (r"(?:deep\s+(?:inside|in|within|into)|(?:in|at)\s+the\s+(?:core|center|centre|middle|interior|depth)s?\s+of)\s+(?P<of>.+?)", "in", "away"),
    (rf"(?:at|on|along|near)\s+the\s+(?:inner|inside)\s+{_BORDER}\s+of\s+(?P<of>.+?)", "in", "near"),
    (rf"(?:at|on|along|near)\s+the\s+outer\s+{_BORDER}\s+of\s+(?P<of>.+?)", "out", "near"),
    (rf"(?:at|on|along|near)\s+the\s+{_BORDER}\s+of\s+(?P<of>.+?)", None, "near"),
    (rf"(?:at|on|along|near)\s+the\s+(?P<of>.+?)\s+{_BORDER}", None, "near"),
    (rf"{_OUT}\s+(?P<of>.+?)", "out", None),
    (rf"{_IN}\s+(?P<of>.+?)", "in", None)))


def zone(phrase, region_of) -> dict | None:
    if not isinstance(phrase, str):
        return None
    for pattern, side, edge in _SAID:
        found = pattern.fullmatch(phrase)
        if not found:
            continue
        of = re.sub(r"(?i)^(?:the|a|an|any|each)\s+", "", found["of"].strip())
        if not region_of(of):
            continue
        which = re.sub(r"(?i)^(?:all\s+)?(?:the\s+)?cells?$", "", (found["which"] or "").strip())
        return {"which": which, "region": of, "side": side, "edge": edge, "far": found.groupdict().get("far") or (EDGE if edge else None)}
    return None


def words(said) -> str:
    """What `zone` read, as a phrase without the cells it is of: `zone(words(z))` is `z` again."""
    if not said["edge"]:
        return f"{'inside' if said['side'] == 'in' else 'outside'} {said['region']}"
    if said["side"] is None:
        return f"within {said['far']} of the edge of {said['region']}"
    way = "within" if said["edge"] == "near" else "farther than"
    return f"{'inside' if said['side'] == 'in' else 'outside'} {said['region']}, {way} {said['far']} {'of' if way == 'within' else 'from'} its edge"
