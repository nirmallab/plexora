"""Where a bundle's image crops are cut, and the crops themselves.

Only around results the person corrected: cells whose call changed when a gate
was moved, and outlines that were redrawn or refused. Never more than
`MAX_CROPS`, never larger than `SIDE`, never more than `MAX_SHARE` of the image
in all contributions together, and never closer than `GAP` to one another, so
the tissue between them cannot be put back together.
"""

from __future__ import annotations

import io
import math
import random
import secrets

from plexora.contribution.permission import NotAllowed

SIDE = 256
MAX_CROPS = 40
PER_DECISION = 4
GAP = SIDE
MAX_SHARE = 0.05
#: Outcomes that say the suggestion was not what the person wanted.
CORRECTED = ("adjusted", "replaced", "rejected", "reverted")


class Plan:
    """The rectangles chosen so far; `places` are those of earlier contributions."""

    def __init__(self, width, height, places=()):
        self.width, self.height = int(width or 0), int(height or 0)
        self.taken = [tuple(p) for p in places if len(p) == 3]
        self.budget = MAX_SHARE * self.width * self.height - sum(side * side for _x, _y, side in self.taken)
        self.count = 0

    @property
    def full(self) -> bool:
        return self.count >= MAX_CROPS or self.budget < SIDE * SIDE

    def take(self, x, y):
        """The corner of a crop centred near `(x, y)`, or None when it may not be cut."""
        if self.full or min(self.width, self.height) < SIDE or not (math.isfinite(x) and math.isfinite(y)):
            return None
        if not (0 <= x < self.width and 0 <= y < self.height):
            return None
        left = min(max(0, round(x) - SIDE // 2), self.width - SIDE)
        top = min(max(0, round(y) - SIDE // 2), self.height - SIDE)
        for ox, oy, side in self.taken:
            if left < ox + side + GAP and ox < left + SIDE + GAP and top < oy + side + GAP and oy < top + SIDE + GAP:
                return None
        self.taken.append((left, top, SIDE))
        self.budget -= SIDE * SIDE
        self.count += 1
        return left, top


def _png(array) -> bytes:
    """A grey PNG of the pixels and nothing else: no text, no date, no resolution."""
    import numpy as np
    from PIL import Image

    array = np.asarray(array)
    if array.dtype != np.uint8:
        array = array.astype(np.uint16)
    out = io.BytesIO()
    Image.fromarray(array).save(out, format="PNG")
    return out.getvalue()


def _pixels(array):
    """Pixels as 8- or 16-bit numbers; anything else is scaled over its own range."""
    import numpy as np

    array = np.asarray(array)
    if array.dtype in (np.uint8, np.uint16):
        return array
    array = np.nan_to_num(array.astype(np.float64), posinf=0.0, neginf=0.0)
    low, high = float(array.min()), float(array.max())
    return ((array - low) / (high - low) * 65535 if high > low else array * 0).astype(np.uint16)


def _ends(value):
    """`(low, high)` of a gate; a lone threshold is a low end."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value), math.inf
    if isinstance(value, list) and len(value) == 2 and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
        return float(value[0]), float(value[1])
    return None


def _outline(value):
    if isinstance(value, list) and len(value) >= 3 and all(
            isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p) for p in value):
        return [(float(x), float(y)) for x, y in value]
    return None


class _Gate:
    """A moved gate: crops at cells whose call it changed, and masks of the
    calls before and after (0 no cell, 1 negative, 2 positive)."""

    def __init__(self, table, marker, first, last):
        import numpy as np

        geometry = table.geometry()
        roles = table._project.roles  # noqa: SLF001 - the same reads physical_coordinates makes
        id_column = roles.cell_id if roles.cell_id in geometry.columns else "id"
        self.ids = geometry[id_column].to_numpy()
        self.x = geometry[roles.x].to_numpy().astype(float)
        self.y = geometry[roles.y].to_numpy().astype(float)
        values = np.asarray(table.columns([marker])[marker], dtype=float)
        self.before = (values >= first[0]) & (values <= first[1])
        self.after = (values >= last[0]) & (values <= last[1])

    def centres(self):
        import numpy as np

        changed = np.flatnonzero(self.before != self.after)
        order = changed.tolist()
        random.SystemRandom().shuffle(order)
        return [(self.x[i], self.y[i]) for i in order[:400]]

    def masks(self, labels, corner):
        import numpy as np

        if labels is None:
            return {}
        try:
            ids = self.ids.astype(np.int64)
        except (TypeError, ValueError):
            return {}
        out = {}
        for name, called in (("before", self.before), ("after", self.after)):
            out[name] = (np.isin(labels, ids).astype(np.uint8)
                         + np.isin(labels, ids[called]).astype(np.uint8))
        return out


class _Shape:
    """A suggested outline and the one kept, if any: one crop, filled masks."""

    def __init__(self, first, last):
        self.first, self.last = first, last

    def centres(self):
        points = self.last or self.first
        return [(sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))]

    def masks(self, labels, corner):
        import numpy as np
        from PIL import Image, ImageDraw

        out = {}
        for name, points in (("before", self.first), ("after", self.last)):
            if points:
                canvas = Image.new("L", (SIDE, SIDE), 0)
                ImageDraw.Draw(canvas).polygon([(x - corner[0], y - corner[1]) for x, y in points], fill=1)
                out[name] = np.asarray(canvas)
        return out


def _targets(decisions, data):
    """What each corrected decision points at, in the order they were made."""
    for decision in decisions:
        row = decision.row
        if row.get("outcome") not in CORRECTED:
            continue
        first, last = _outline(row.get("suggested")), _outline(row.get("kept"))
        if first or last:
            yield decision, _Shape(first, last)
            continue
        first, last = _ends(row.get("suggested")), _ends(row.get("kept"))
        if (row.get("slot") == "gate" and row.get("outcome") == "adjusted" and first and last and first != last
                and data.table.available and row.get("marker") in data.table.markers
                and data.project.roles.x and data.project.roles.y):
            yield decision, _Gate(data.table, row["marker"], first, last)


def _channel(names, marker, subject):
    """The image channel of a table's marker: the same name, else the same known marker."""
    if not marker:
        return None
    if marker in names:
        return names.index(marker)
    known = subject(marker)
    return next((i for i, name in enumerate(names) if known.startswith("m:") and subject(name) == known), None)


def _nuclear(channels, subject):
    """The first DNA channel, to see the cells in. `subject`: name -> marker id."""
    return next((i for i, name in enumerate(channels) if subject(name) == "m:dapi"), None)


def _labels(data, corner):
    """The mask's cell ids under a crop, or None without a mask."""
    import numpy as np

    seg = data.project.segmentation
    if not seg.available:
        return None
    x, y = corner
    labels = np.asarray(data.segmentation.read_region(seg.extra_levels, (x, y, x + SIDE, y + SIDE)))
    return labels.reshape(labels.shape[-2:]) if labels.shape[-2:] == (SIDE, SIDE) else None


def cut(data, decisions, places, subject):
    """`(crops, places, note)`: each crop `{id, decision, channels, files}`.

    `note` is why there are none, for the preview, or None.
    """
    from plexora.server.utils.source_image import SourceImage

    image = data.image
    if not image.channels or data.project.image.is_blank:
        return [], [], "no_image"
    if data.project.image.is_volumetric or image.volume() is not None:
        return [], [], "volume"
    plan = Plan(*image.size, places)
    if plan.full:
        return [], [], "image_too_small" if not plan.taken else "limit_reached"
    already = len(plan.taken)
    crops = []
    with SourceImage(data) as source:
        if source.is_brightfield:
            return [], [], "brightfield"
        names = list(image.channel_names)
        dna = _nuclear(names, subject)
        chosen = []
        for decision, target in _targets(decisions, data):
            here = 0
            for x, y in target.centres():
                if here >= PER_DECISION or plan.full:
                    break
                corner = plan.take(x, y)
                if corner is not None:
                    here += 1
                    chosen.append((decision, target, corner))
            if plan.full:
                break
        for decision, target, corner in chosen:
            stained = _channel(names, decision.row.get("marker"), subject)
            wanted = [i for i in dict.fromkeys((stained, dna)) if i is not None]
            if not wanted:
                continue
            x, y = corner
            files, said = {}, []
            for n, index in enumerate(wanted):
                pixels, _box = source.read(index, 0, (x, y, x + SIDE, y + SIDE))
                pixels = _pixels(pixels)
                if pixels.shape != (SIDE, SIDE):
                    raise NotAllowed("unreadable", "The image could not be read.")
                files[f"c{n}.png"] = _png(pixels)
                said.append(subject(names[index]))
            for name, mask in target.masks(_labels(data, corner) if isinstance(target, _Gate) else None, corner).items():
                files[f"{name}.png"] = _png(mask)
            crops.append({"id": secrets.token_hex(8), "decision": decision.id, "channels": said, "files": files})
    return crops, [list(p) for p in plan.taken[already:]], None if crops else "nothing_corrected"
