"""The home page's Recent rows for notebooks (`Plugin.recent_factory`).

The newest notebooks by their database file's time, so only the rows shown are
opened (the home page is drawn often; an install with many notebooks must not
read every one). A notebook whose folder is not reachable is left out.
"""

from __future__ import annotations

import datetime


def rows(limit=3) -> list:
    """`[{title, meta, href, opened, tone, icon}]`, newest first."""
    from plexora.plugins.scimap.server import store

    found = []
    for notebook_id in store._read_index():  # noqa: SLF001 -- the store's own index
        if not store.valid_id(notebook_id):
            continue
        try:
            stamp = store._db_path(notebook_id).stat().st_mtime  # noqa: SLF001
        except (OSError, store.UnknownNotebook):
            continue
        found.append((stamp, notebook_id))
    out = []
    seen = set()
    for stamp, notebook_id in sorted(found, reverse=True):
        if len(out) == limit:
            break
        try:
            row = store.summary(store.load(notebook_id))
        except Exception:  # noqa: BLE001 -- a damaged notebook is left out of a shortcut list
            continue
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        steps = int(row.get("steps") or 0)
        when = row.get("updated_at") or stamp
        # The data's name leads, as on the Samples page: most notebooks are called "Analysis" or "Dataset analysis".
        name = (row.get("context") or {}).get("name")
        own = None if row["title"].startswith(("Analysis", "Dataset analysis")) else row["title"]
        out.append({
            "title": name or row["title"],
            "meta": (own if own and name else "Analysis notebook") + " · " + (f"{steps} step{'' if steps == 1 else 's'}" if steps else "no steps yet"),
            "href": f"plugins/scimap/notebook/{row['id']}",
            # The projects' `lastOpenedAt` is this machine's local time with no zone: the same here.
            "opened": datetime.datetime.fromtimestamp(float(when)).isoformat(),
            "tone": "notebook",
            "icon": "fa-book-open",
        })
    return out
