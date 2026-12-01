# Follow-up: candidate data out of the QC session record (proposed, 2026-12-01)

Not started. This is the next step after the AutoQC stalls fixed in
`0be5f17c` and `76312c88` and the batched consolidation deletes
(`AUTOQC_PARALLEL.md`, Round 4). It makes every answer in a large AutoQC
session cheaper, and it matters more as images get more candidates.

## The cost

A QC session's whole state is one file, `session.json`. Every
`engine_for` block takes the session's lock, loads the file, and saves it
on exit when anything changed. With 32 lanes that lock is the queue
everything waits in. `0be5f17c` made the waiting cheap: orjson,
no write when nothing changed, and readers that sleep until woken. It did
not make the record smaller. Every answer, every packet issued and every
bulk merge still parses and rewrites the whole file under the lock.

On LSP35766A (51 channels, 465 candidates) the record ended at
**20.9 MB**, and 98 % of it was candidate units:

| Candidate field | Size | What it is |
|---|---|---|
| `mask` (`bits`) | 10.1 MB | the candidate's footprint on the scan grid, `cand.encode_mask` |
| `variants` | 3.7 MB | outline choices shown in a packet (almost all of it `standard`) |
| `envelope_geometry` | 3.7 MB | where refinement may look |
| `geometry` | 2.2 MB | the outline written as the ROI |
| everything else | 0.3 MB | metrics, decision, refinement, notes, ... |

Checks, channels and the final unit add 0.2 MB. Taking out `mask`,
`variants` and `envelope_geometry` leaves about 3.4 MB, roughly 6 times
smaller. Taking `geometry` out too leaves about 1.2 MB. With orjson this
record took about 81 ms to load and 24 ms to dump, plus writing 21 MB. A
look that changes nothing still cost about 0.2 s of lock time on the
loaded machine. Both should shrink roughly in proportion to the record;
that is an estimate to be measured, not a measurement.

## What would move

Move `mask`, `variants` and `envelope_geometry`. Keep `geometry` inline for
now: it is read nearly everywhere (consolidation, ROI writes, status,
reports), and it is the smallest of the four.

Where each is written and read today (paths under `plexora/plugins/qc/`,
lines as of 2026-12-01):

- **`mask`**
  - Written by `server/bulk.py:145`, `server/check_candidates.py:195`,
    `:235` and `server/transitions.py:500` (a split or merge).
  - Read through `QCEngine.mask_of` (`server/engine.py:311`), which is
    already the seam, except `server/transitions.py:114-119`, which reads
    `candidate["mask"]` directly.
- **`variants`**
  - Computed lazily and cached on the unit in `server/packets.py:360`;
    cleared by `server/transitions.py:502`.
  - Read by `server/mirror_script.py:123-131`, `server/sheets.py:411`,
    `:750`, `:799` and `server/transitions.py:449`.
- **`envelope_geometry`**
  - Set in `server/engine.py:512-533` (refinement) and `:742`,
    `server/transitions.py:505`, `server/check_candidates.py:200` and `:239`,
    `server/consolidate.py:309`, `server/region_write.py:47`, and
    `capabilities_segment.py:646` and `:730`.
  - Read by `capabilities.py:1170-1310`, `server/report.py:67`, and
    `server/engine.py:869`, which copies it into the result document's
    candidate record.

## Proposed shape

- **Content-addressed blobs beside the record**: `<session dir>/blobs/<sha1>`,
  write-once (temp file and rename), written before the record that names
  them is saved. A unit keeps `mask_ref`, `variants_ref` and
  `envelope_ref`, plus what status needs without the blob: the mask's
  shape and pixel count.
- **Why content-addressed**:
  - A blob never changes, so it needs no lock.
  - The server and a `plexora mcp serve` process can both read it.
  - A lane can name the blob in a packet without holding the session lock.
  - An undo or replay that brings back an older unit still finds that
    unit's blob.
- **Accessors**: keep `QCEngine.mask_of` and add `variants_of` and
  `envelope_of`, then route the direct reads listed above through them.
  An accessor reads an inline value first, so old records and the tests
  that build units by hand keep working with no migration.
- **Cache**: an in-process LRU of decoded blobs keyed by hash. A
  candidate's mask is decoded again for its packet, its transitions and its
  refinement.
- **Clean-up**: blobs live in the session folder and go with it. Blobs a
  split or refinement left unreferenced can be swept when the session
  finishes.

## Check before starting

- **Status output**: `qc_session_status(detail="full")` returns every
  unit's fields. Decide whether it should return refs or nothing; it should
  never inline the blobs.
- **Replayed units**: 42 units here were replayed from an earlier result.
  Find where their masks come from.
- **Whole-record copies**: anything that copies the session folder must
  carry `blobs/` too. Bundles never carry `.agent` (`bundles.py`, `NEVER`),
  and `reset_qc`/`restore_qc` work on the result document, not the session.
- **Gating**: gating sessions use the same store. Measure a large panel's
  record before deciding whether it needs the same change.

## How to measure it

- **Bench**: `plexora/ai/bench_qc.py`,
  `run_synthetic(["cyclic"], arms=("harness:32",), latency_scale=0.05, jitter=0.3)`.
  Pad the record to the live size by patching `SessionStore.create` to add
  a live record's `units` under a dummy key, and wrap load and save to
  count them. Compare wall time and the load and save counts. The
  `result_signature` and check states must be identical before and after.
- **Live**: run py-spy `record --format raw` against the server during an
  AutoQC run and compare the share of samples in `SessionStore.load`/`save`
  under `engine_for`.

## Two smaller costs of the same shape

Both showed up profiling the end of the same session.

- **The ROI document is re-validated on every load.**
  - `ROIRepository.load` runs `schema.normalize_state`, which calls
    `validate_geometry` on every region, every time.
  - `service.create_roi` loads it 3 times (its own read, `apply`, then
    `get_roi`), and QC writes one region per confirmed candidate
    (`write_candidate`). Late in a session each answer pays 3 full
    validations of every region on the image. With ~320 regions here that
    was about 0.35 s per load, estimated from the profile's share.
  - **Remedy**: cache the normalised state by the stored blob's digest
    (`ROIRepository.digest` already hashes it), or have `create_roi`
    return the feature from the state it applied instead of reloading.
- **The QC result document is encoded twice per save.**
  - `results.save` runs `_canonical` (stdlib `json.dumps`,
    `sort_keys=True`) once to store the document and again in `revision`
    for the hash.
  - Its candidate records carry each finding's geometry and envelope, and
    `record_candidate` loads and saves the whole document once per
    candidate. On LSP35766A after the run the document was 10.5 MB: 180 ms
    to load and 266 ms per canonical encode. That is about 0.7 s of
    encoding and loading for every candidate written, before the write
    itself.
  - **Remedy**: as for the session store, use orjson (`OPT_SORT_KEYS`),
    encode once and hash those bytes, and batch where a loop saves per
    item.
