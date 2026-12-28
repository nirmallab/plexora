"""Marker names the knowledge base does not recognise, for its review queue.

`offer(names, modality, dataset_key)` is called once a dataset has opened. It
checks a few cheap things and hands the rest to the telemetry writer thread,
which reads each name with the shared resolver (`biocognia_markers.resolve`),
keeps the ones that are unresolved, ambiguous or taught by the user, drops
whatever does not look like a marker's name (`sanitize`), and holds the rest
in memory for the settings page (`waiting`). Only when marker reports are
allowed (`config.marker_reports_allowed`) does a short-lived thread post them,
through the uploader's own HTTP path and install token.

What never leaves:

- a transcript panel's names: only a protein modality is read at all, a panel
  longer than `MAX_PANEL` is taken for genes, and so is a project that holds
  transcripts or spatial expression;
- the names of Plexora's sample data, and of a dataset a tutorial opened;
- the project, its files, its samples, the person: none of them is in the
  request, and a name that equals one of them is dropped.

A dataset is reported once for each version of the resolver and the knowledge
base (`markers.json`, beside the queue, which holds hashes and no name). A
report that fails is tried once more, the next time that dataset opens.
Nothing here raises to a caller, and nothing runs while telemetry is off.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import unicodedata
from collections import OrderedDict

from plexora import _work
from plexora.telemetry import config, environment
from plexora.telemetry.client import telemetry

MARKERS_PATH = "/v1/telemetry/markers"
SCHEMA = 1
PRODUCT = "plexora"
LEDGER = "markers.json"

#: What an image or a table of antibody stains is called (`ImageSpec.modality`
#: and the vendors' words). Anything else, a new word included, is not read.
PROTEIN_MODALITIES = frozenset({
    "multiplex", "protein", "antibody", "imaging", "fluorescence", "if", "mif", "cycif", "codex",
    "phenocycler", "imc", "mibi", "ihc", "mihc", "cosmx_protein", "geomx_protein"})
#: A layer or bundle that says a project's names are genes.
_GENE_WORDS = frozenset({"transcripts", "expression", "visium", "visium_hd", "visium_bins",
                         "visium_spots", "xenium", "xenium_morphology", "merscope"})
MAX_NAMES = 64
MAX_LENGTH = 40
#: More names than any antibody panel has: a gene table that says otherwise.
MAX_PANEL = 200
MAX_WAITING = 256
MAX_LEDGER = 2000
MAX_ATTEMPTS = 2

_lock = threading.Lock()
_post_lock = threading.Lock()
_waiting: OrderedDict = OrderedDict()


# -- a name that may be sent ----------------------------------------------------

_PUNCTUATION = frozenset(" -_./()+:'*#[]")
_LONG_NUMBER = re.compile(r"\d{6,}")
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
          r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_DATE = re.compile(
    r"(?<!\d)(?:(?:19|20)\d{2}[-_/. ]\d{1,2}(?:[-_/. ]\d{1,2})?(?!\d)|\d{1,2}[-_/. ]\d{1,2}[-_/. ](?:19|20)\d{2}(?!\d)"
    r"|\d{1,4}[-/._ ]\d{1,2}[-/._ ]\d{1,4}(?!\d))"
    rf"|(?<![a-z]){_MONTH}[-_/. ]*\d{{1,2}}[-_/. ]+(?:19|20)?\d{{2}}(?!\d)"
    rf"|\d{{1,2}}[-_/. ]*{_MONTH}[-_/. ]*(?:19|20)?\d{{2}}(?!\d)",
    re.IGNORECASE)
_PATH = re.compile(r"^[~/.]|^[a-z]:|/\s*$|//|\.(?:tiff?|qptiff|svs|czi|nd2|lif|csv|tsv|txt|xlsx?|h5|h5ad"
                   r"|zarr|parquet|json|ya?ml|png|jpe?g|pdf|zip|gz|py|ipynb|plexora)$", re.IGNORECASE)
_URL = re.compile(r"(?<![a-z0-9])(?:https?|ftp|mailto|www)(?![a-z0-9])|://"
                  r"|[a-z0-9-]+\.(?:com|org|net|edu|gov|io|ai|co|dev|app|info|uk|de|fr|cn|jp|ch|eu)(?![a-z0-9])",
                  re.IGNORECASE)
_HEX = re.compile(r"(?<![0-9a-z])(?=[0-9a-f-]*\d)(?=[0-9a-f-]*[a-f])[0-9a-f]{4,}(?:-?[0-9a-f]{4,}){2,}(?![0-9a-z])",
                  re.IGNORECASE)
_MAC = re.compile(r"(?:[0-9a-f]{2}:){3}", re.IGNORECASE)
_PERSON = re.compile(r"(?<![a-z])(?:patient|subject|donor|participant|mrn|dob|accession|case|biopsy|specimen|slide)"
                     r"(?![a-z])", re.IGNORECASE)
_METAL = re.compile(r"^\d*[A-Z][a-z]?\d{2,3}Di[\s_-]+")
#: Digits in one name, wherever they stand: a telephone or record number
#: written in groups has more.
_MAX_DIGITS = 8


def _allowed_character(ch) -> bool:
    """A Latin or Greek letter, a plain digit or the punctuation marker names use."""
    return ch in _PUNCTUATION or ("0" <= ch <= "9") or (
        ch.isalpha() and unicodedata.name(ch, "").startswith(("LATIN ", "GREEK ")))


def _flat(text) -> str:
    return re.sub(r"[\W_]", "", str(text).casefold())


def sanitize(name, own=frozenset()) -> str | None:
    """`name` as it may be sent, or None. The service checks the same shapes
    again (backend/src/telemetry/markers.ts); what it would refuse is not sent. `own`: the user's, machine's,
    projects' and samples' names; a name equal to one of them is dropped, and
    so is one that shares a word with one, or has the login or the host in it
    (`_own_names`)."""
    text = unicodedata.normalize("NFKC", str(name)).strip()
    if not text or len(text) > MAX_LENGTH or not all(map(_allowed_character, text)):
        return None
    flat = _flat(text)
    if len(flat) < 2 or not any(ch.isalpha() for ch in flat):
        return None
    for shape in (_LONG_NUMBER, _DATE, _PATH, _URL, _HEX, _MAC, _PERSON):
        if shape.search(text):
            return None
    # `123-456` is six digits in a row too, and more than two short parts between slashes is a folder.
    if _LONG_NUMBER.search(flat) or (text.count("/") > 1 and any(len(part.strip()) > 3 for part in text.split("/")[1:])):
        return None
    if sum(ch.isdigit() for ch in _METAL.sub("", text)) > _MAX_DIGITS:
        return None
    whole = getattr(own, "whole", own)
    if flat in {_flat(value) for value in whole}:
        return None
    if _words(text) & getattr(own, "parts", frozenset()):
        return None
    words = getattr(own, "words", ())
    if any(word in re.split(r"[\W_]+", text.casefold()) or (len(word) >= 5 and _flat(word) in flat)
           for word in words):
        return None
    return text


def _words(text) -> frozenset:
    """The words of a name with a letter in them, three characters or more."""
    return frozenset(word for word in re.split(r"[\W_]+", str(text).casefold())
                     if len(word) >= 3 and any(ch.isalpha() for ch in word))


class _Own:
    """Names that are never sent: `whole` when a name equals one, `words` when
    a name holds one, `parts` (the words of the whole names) when it has one as
    a word: a channel called `Smith` in the project `Smith_biopsy`."""

    def __init__(self, whole=(), words=()):
        self.whole, self.words = frozenset(whole), frozenset(words)
        self.parts = frozenset().union(*(_words(value) for value in self.whole))


def _own_names(dataset_key, project) -> _Own:
    import getpass
    import socket
    from pathlib import Path

    from plexora.telemetry import redact

    whole, words = set(redact.personal_names()), set()
    for getter in (getpass.getuser, lambda: Path.home().name, lambda: socket.gethostname().split(".")[0]):
        try:
            value = str(getter() or "").strip().casefold()
        except Exception:
            continue
        if len(value) >= 3:
            words.add(value)
    whole.add(str(dataset_key))
    whole.update(_project_names(project))
    try:
        from plexora.server.models import datasets

        whole.update(record.name for record in datasets.load_all().values())
    except Exception:
        pass
    return _Own(whole, words)


def _sources(project):
    """The files and addresses a project reads."""
    found = [getattr(getattr(project, "image", None), "src", None),
             getattr(getattr(project, "segmentation", None), "source", None),
             getattr(getattr(project, "dataset", None), "src", None)]
    try:
        found += [layer.src for layer in project.all_layers]
    except Exception:
        pass
    return [str(value) for value in found if value]


def _project_names(project):
    """What a project, its samples and its files are called."""
    if project is None:
        return
    for field in ("name", "label", "title", "sample", "sample_id"):
        value = getattr(project, field, None)
        if isinstance(value, str) and value:
            yield value
    for source in _sources(project):
        tail = re.split(r"[\\/]", source.rstrip("/\\"))[-1]
        yield tail
        yield tail.split(".")[0]
    # One image's share of a table: `{column: its image id}`.
    for value in (getattr(getattr(project, "dataset", None), "subset", None) or {}).values():
        for said in value if isinstance(value, (list, tuple)) else (value,):
            yield str(said)


# -- which datasets -------------------------------------------------------------


def _project(dataset_key):
    try:
        from plexora.server.models.project import Project

        return Project.find(str(dataset_key))
    except Exception:
        return None


def _is_sample(project) -> bool:
    """One of Plexora's own samples: a project read from its example folder,
    or named for a sample the website opened."""
    if project is None:
        return False
    try:
        from plexora import samples

        if str(getattr(project, "name", "")) in samples.SAMPLES:
            return True
        folder = os.path.realpath(samples.folder()) + os.sep
        return any(os.path.realpath(source).startswith(folder) for source in _sources(project)
                   if "://" not in source)
    except Exception:
        return False


def _holds_genes(project) -> bool:
    try:
        said = {str(layer.modality or "") for layer in project.all_layers}
        said |= {str(bundle.get("format") or "") for bundle in project.bundles or ()}
    except Exception:
        return False
    return bool(said & _GENE_WORDS)


def _protein(modality) -> bool:
    return str(modality or "").strip().lower() in PROTEIN_MODALITIES


# -- what would be sent ---------------------------------------------------------


def _versions():
    """`(resolver version, knowledge base version)`, or None when the installed
    biocognia_markers has no `identify`: what it cannot read is not what the
    knowledge base lacks."""
    from biocognia_markers import resolve

    from plexora.ai import vocabulary

    if not hasattr(resolve, "identify"):
        return None
    return str(resolve.RESOLVER_VERSION), str(vocabulary.load()["shipped_graph"].shipped_version)


def _taught(loaded):
    """The ids of overlay markers a person wrote or added a spelling to."""
    from biocognia_markers import overlay

    from plexora.ai import vocabulary

    if loaded["graph"] is loaded["shipped_graph"]:
        return frozenset()
    return frozenset(mid for path in vocabulary.overlay_paths()
                     for mid, item in overlay.read(path).get("markers", {}).items()
                     if (item.get("origin") or {}).get("source") == "user")


def _entries(names, own) -> list:
    """`[{name, key, status, taught_as?}]`, at most `MAX_NAMES`, one for each
    key."""
    from biocognia_markers import resolve

    from plexora.ai import vocabulary

    loaded = vocabulary.load()
    shipped, everything = loaded["shipped_graph"], loaded["graph"]
    said_by_user = _taught(loaded)
    out, seen = [], set()
    for name in names:
        found = resolve.identify(shipped, name)
        if found["status"] not in ("unresolved", "ambiguous") or found["key"] in seen:
            continue
        text = sanitize(name, own)
        # The marker's part alone as well: `03_smith_AF488` is a name in disguise.
        if text is None or sanitize(found["parts"]["core"], own) is None:
            continue
        entry = {"name": text, "key": found["key"], "status": found["status"]}
        if said_by_user:
            ids, _how = resolve.candidates(everything, name)
            if len(ids) == 1 and ids[0] in said_by_user and re.fullmatch(r"m:[^\W_][\w.-]{0,60}", ids[0]):
                entry.update(status="taught", taught_as=ids[0])
        seen.add(found["key"])
        out.append(entry)
        if len(out) == MAX_NAMES:
            break
    return out


def _build(names, modality, dataset_key) -> dict | None:
    """The request's body, or None when this dataset is not one to report."""
    names = list(names or ())
    if not _protein(modality) or not names or len(names) > MAX_PANEL:
        return None
    versions = _versions()
    if versions is None:
        return None
    project = _project(dataset_key)
    if _is_sample(project) or _holds_genes(project):
        return None
    return {"schema": SCHEMA, "product": PRODUCT, "kb_version": versions[1], "resolver_version": versions[0],
            "modality": str(modality).strip().lower(),
            "names": _entries([str(name) for name in names], _own_names(dataset_key, project))}


def preview(names, modality="multiplex", dataset_key="") -> dict:
    """Precisely what `offer` would post for these names, whether or not
    reporting is allowed now: the request's body, with `names` empty when
    nothing would be sent."""
    try:
        body = _build(names, modality, dataset_key)
    except Exception:
        body = None
    return body or {"schema": SCHEMA, "product": PRODUCT, "names": []}


def waiting() -> list:
    """`[{name, key, status}]`: what the datasets this process opened gave,
    reported or not. In memory only; nothing while telemetry is off."""
    if not telemetry.enabled:
        return []
    with _lock:
        return [{field: entry[field] for field in ("name", "key", "status")} for entry in _waiting.values()]


# -- offering ---------------------------------------------------------------------


def offer(names, modality, dataset_key, *, driver=None) -> bool:
    """A dataset has opened with these marker names. Returns whether it was
    handed on. Costs the caller a few checks and one copy of a short list;
    `driver="tutorial"` says a tutorial opened it, and it is left out."""
    try:
        if not telemetry.enabled or driver == "tutorial" or not _protein(modality):
            return False
        if not 0 < len(names) <= MAX_PANEL:
            return False
        taken, key = tuple(names), str(dataset_key)
        telemetry.defer(lambda: _collect(taken, modality, key))
        return True
    except Exception:
        return False


def _allowed() -> bool:
    return bool(telemetry.enabled and getattr(config, "marker_reports_allowed", lambda: False)())


def _collect(names, modality, dataset_key):
    """On the telemetry writer thread: read the names, hold them, and hand a
    report to a thread of its own, since the writer must not wait on a
    network."""
    try:
        body = _build(names, modality, dataset_key)
        if not body or not body["names"]:
            return
        with _lock:
            for entry in body["names"]:
                _waiting[entry["key"]] = entry
                _waiting.move_to_end(entry["key"])
            while len(_waiting) > MAX_WAITING:
                _waiting.popitem(last=False)
        # A command or a notebook keeps no uploader (`_upload`), and sends nothing here either.
        # The website has none because it has no threads: it sends when its worker takes its turn.
        if not _allowed() or not config.endpoint() or not (telemetry._upload or environment.on_website()):
            return
        mark = _mark(dataset_key, body)
        if _attempts(mark) >= MAX_ATTEMPTS:
            return
        if _work.threaded():
            threading.Thread(target=_send, args=(body, mark), name="plexora-telemetry-markers",
                             daemon=True).start()
        else:
            _send(body, mark)
    except Exception as exc:
        config.debug(f"marker names were not read: {type(exc).__name__}")


def _send(body, mark):
    """One attempt. An answer other than "try later" is final."""
    from plexora.telemetry import uploader

    try:
        with _post_lock:
            queue = telemetry.queue
            # Asked again here: the switch may have been turned off since.
            if queue is None or not _allowed() or _attempts(mark) >= MAX_ATTEMPTS:
                return
            token = uploader._token(telemetry, queue, telemetry.client_block(telemetry.mode))
            if token is None:
                _note(mark, _attempts(mark) + 1)
                return
            status, _answer, _headers = uploader._post(
                config.endpoint() + MARKERS_PATH,
                json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), token=token)
            if status == 401:
                queue.set_state("token", None)
            later = status is None or status in (401, 408, 429) or status >= 500
            _note(mark, _attempts(mark) + 1 if later else MAX_ATTEMPTS)
    except Exception as exc:
        config.debug(f"marker names were not sent: {type(exc).__name__}")


# -- once for each dataset ----------------------------------------------------------


def _ledger_path():
    from plexora.telemetry import queue

    if config._prefs_file is not None:  # the website: beside the settings its worker keeps between visits
        return config._prefs_file.with_name(LEDGER)
    return queue.default_path().with_name(LEDGER)


def _mark(dataset_key, body) -> str:
    said = "\0".join((dataset_key, body["resolver_version"], body["kb_version"]))
    return hashlib.sha256(said.encode("utf-8", "replace")).hexdigest()[:24]


def _ledger() -> dict:
    try:
        held = json.loads(_ledger_path().read_text(encoding="utf-8"))
        return held if isinstance(held, dict) else {}
    except (OSError, ValueError):
        return {}


def _attempts(mark) -> int:
    value = _ledger().get(mark, 0)
    return value if isinstance(value, int) else MAX_ATTEMPTS


def _note(mark, attempts):
    held = _ledger()
    held.pop(mark, None)
    held[mark] = attempts
    path = _ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    spare = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    spare.write_text(json.dumps(dict(list(held.items())[-MAX_LEDGER:])), encoding="utf-8")
    os.replace(spare, path)


def _reset_for_tests():
    with _lock:
        _waiting.clear()


__all__ = ["offer", "preview", "sanitize", "waiting"]
