"""The notebook's verdicts as a script that reproduces them with SCIMAP Pro alone.

    verdicts(notebook_id)        (entries, left out): each judged hypothesis in the engine's form
    build(notebook_id, fmt)      (name, mimetype, payload) for `export.build`: `verdicts` (the script, the notebook's
                                 steps first) or `verdicts.json` (the entries)

The verdict is the one the Questions page reads (`questions._verdicts`): the declared row, SCIMAP Pro's judgement of it
after the question's family correction, and the reasons of design the notebook held it back for. The script is written
by the engine (`plexora.intelligence.record.reproduce`).
"""

from __future__ import annotations

import json


def verdicts(notebook_id) -> tuple[list, list]:
    from plexora.intelligence.record import reproduce
    from plexora.plugins.scimap.server import export, notebooks, questions, store

    book = questions.load(notebook_id)
    if not book["hypotheses"]:
        return [], []
    shown = notebooks.view(notebook_id)
    cells = {c["id"]: c for c in shown["notebook"]["cells"]}
    said = questions._verdicts(notebook_id, book, cells)  # noqa: SLF001 -- the page's own verdicts
    document = store.load(notebook_id)
    names = export._variables(document)  # noqa: SLF001 -- the script's data variables
    by_id = {c["id"]: c for c in document.get("cells") or ()}
    families: dict = {}
    for hid, v in said.items():
        if v.get("row") is not None and v.get("sign") is not None:
            families.setdefault(book["hypotheses"][hid]["question"], {})[hid] = v["row"].get("p")
    out, left = [], []
    for hid, h in book["hypotheses"].items():
        v = said.get(hid) or {}
        if v.get("row") is None or v.get("sign") is None or "family" not in v:
            left.append((h["text"], v.get("status") or "untested"))
            continue
        cell = by_id.get(v.get("cell")) or {}
        effective = (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001
        label = effective.get("label") or ((effective.get("kwargs") or {}).get("label"))
        rerun = {"data": names.get(notebooks.data_id_of(document, cell), "adata"), "label": label,
                 "feature": v["row"].get("label")} if cell and label else None
        out.append(reproduce.entry(
            id=hid, question=h["question"], text=h["text"], row=v["row"], sign=v["sign"], family=v["family"],
            q_family=families.get(h["question"]), word=v["status"], populations=h["test"]["row"],
            supposed=bool((h.get("test") or {}).get("supposed")), held=(v.get("short") or [None])[0],
            seen=v["status"] == "seen_first", outdated=v["status"] == "outdated", rerun=rerun, same=bool(v.get("same"))))
    return out, left


def build(notebook_id, fmt) -> tuple[str, str, str]:
    from plexora.intelligence.record import reproduce
    from plexora.plugins.scimap.server import export, notebooks, store

    document = store.load(notebook_id)
    name = export._slug(document.get("title") or "notebook")  # noqa: SLF001
    entries, left = verdicts(notebook_id)
    if fmt == "verdicts.json":
        return (f"{name}-verdicts.json", "application/json",
                json.dumps({"verdicts": entries, "left_out": [{"hypothesis": t, "why": w} for t, w in left]}, indent=1,
                           default=str))
    program = export.script(document, notebooks.work_of(document))
    return (f"{name}-verdicts.py", "text/x-python",
            reproduce.script(entries, title=document.get("title") or "SCIMAP notebook", program=program, left_out=left))


__all__ = ["build", "verdicts"]
