"""Text cut to a budget, never inside a sentence."""

from __future__ import annotations

import re

#: A sentence ends at a stop followed by a space and a capital, a digit or an opening quote or bracket.
_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[“])")
#: A stop that ends no sentence.
_SHORT = re.compile(r"(?:\b(?:e\.g|i\.e|vs|cf|al|etc|approx|Fig|No|Dr)|(?:^|\s)[A-Z])\.$")
_TIGHT = (("tumour", "tumor"), ("leukaemia", "leukemia"), ("anaemia", "anemia"), ("haem", "hem"),
          ("oesophag", "esophag"), ("oestrogen", "estrogen"), ("coeliac", "celiac"), ("ischaem", "ischem"),
          ("oedema", "edema"), ("fibre", "fiber"), ("signalling", "signaling"))


def sentences(text) -> list:
    """The sentences of `text`, spaces folded."""
    out: list = []
    for part in _END.split(" ".join(str(text or "").split())):
        if out and _SHORT.search(out[-1]):
            out[-1] = f"{out[-1]} {part}"
        elif part:
            out.append(part)
    return out


def ended(text) -> str:
    """`text` with its spaces folded and a stop at its end."""
    text = " ".join(str(text or "").split())
    return text if not text or text[-1] in ".!?:" else f"{text}."


def whole(text, limit: int) -> str:
    """As many whole sentences of `text`, from the first, as fit in `limit` characters; empty when none does."""
    out = ""
    for sentence in sentences(text):
        longer = f"{out} {sentence}".strip()
        if len(longer) > limit:
            break
        out = longer
    return out


def american(text) -> str:
    """The marker graph's British spellings as this package writes them."""
    text = str(text or "")
    for british, here in _TIGHT:
        text = text.replace(british, here).replace(british.capitalize(), here.capitalize())
    return text
