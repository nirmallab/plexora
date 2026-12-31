"""Words and numbers in a sentence, the same way everywhere in the investigation."""

from __future__ import annotations

import hashlib
import json
import re



def _fold(word: str) -> str:
    """A lowercased word's plural folded to its singular (`cells` -> `cell`, `bodies` -> `body`)."""
    if len(word) < 4 or not word.endswith("s") or word.endswith(("ss", "us", "is", "as", "os", "ys")):
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    return word[:-1]

#: A number as a sentence writes it: a token of its own, or with a unit run on (`50um`, `2x`, `95%`). Digits
#: inside a name are the name's -- `CD8`, an IMC channel `98922Yb174Di`, `3rd` -- so the number must neither
#: follow a letter nor run into one.
_NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)?(?:e[-+]?\d+)?%?"
                     r"(?=(?:x|fold|um|µm|μm|nm|mm|px)?(?!\w|[.,]\w))")
#: The level of an interval (`95% CI`, `90% confidence interval`) names the interval, not a result.
_LEVEL = re.compile(r"\s*(?:CI|CrI|confidence|credible)\b", re.IGNORECASE)
_LEVELS = frozenset({"50", "80", "90", "95", "99"})
_SPLIT = re.compile(r"[^0-9a-zA-Z+\-]+")
STOP = frozenset("""a an and are as at be been being between by can could did do does for from had has have how if in
into is it its of on or than that the their there these this those to vs versus was were what when where whether which
while who why will with within would same other more less""".split())


def words(text) -> list:
    """Lowercased words, plurals folded, stop words kept (order kept)."""
    out = []
    for part in _SPLIT.split(str(text or "")):
        part = part.strip("-").lower()
        if part:
            out.append(_fold(part))
    return out


def tokens(text) -> list:
    """The content words of `text`: lowercased, plurals folded, no stop words."""
    return [w for w in words(text) if w not in STOP and not w.isdigit()]


def overlap(a, b) -> float:
    """Jaccard overlap of two token collections."""
    a, b = set(a or ()), set(b or ())
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def numbers(text) -> list:
    """Every number written in `text`, as written; an interval's level (the `95` of `95% CI`) is not one."""
    text = str(text or "")
    return [m.group(0).rstrip("%") for m in _NUMBER.finditer(text)
            if not (m.group(0).endswith("%") and m.group(0)[:-1] in _LEVELS and _LEVEL.match(text, m.end()))]


_THOUSANDS = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?")


def _written(number: str) -> str:
    """A number as one value however it is written: thousands separators and trailing decimal zeros aside
    (`1,234` is `1234`, `30.0` is `30`, `0.010` is `0.01`); its sign kept as written."""
    sign = number[0] if number[:1] in "+-" else ""
    body = number[len(sign):]
    if _THOUSANDS.fullmatch(body):
        body = body.replace(",", "")
    if "." in body and "e" not in body.lower():
        body = body.rstrip("0").rstrip(".") or "0"
    return sign + body


def unheld(text, allowed) -> list:
    """The numbers `text` writes that `allowed` (numbers as some cited text writes them) does not hold, as
    `text` writes them. One value is one number however it is written (`30` and `30.0`, `+0.87` and `0.87`); a
    sign in `text` may be dropped against an unsigned `allowed`, never turned around (`-0.87` is not `+0.87`)."""
    held = {_written(a) for a in allowed}
    out = []
    for number in numbers(text):
        value = _written(number)
        if value in held or (value[:1] in "+-" and value[1:] in held) or (value[:1] not in "+-"
                                                                          and "+" + value in held):
            continue
        out.append(number)
    return out


def canonical(value) -> str:
    """`value` as canonical JSON: sorted keys, no spaces, floats as written by repr."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=True)


def digest(value, size: int = 16) -> str:
    return hashlib.blake2b(canonical(value).encode("utf-8"), digest_size=size).hexdigest()


def short(value, size: int = 8) -> str:
    return digest(value, size)
