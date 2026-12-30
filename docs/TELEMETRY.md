# Telemetry

Plexora's usage telemetry is allowlisted field by field, can be turned off,
and is never required: Plexora is fully functional air-gapped, and no viewer,
plugin, analysis, import, rendering, remote-node, notebook, desktop or agent
feature depends on the telemetry service. This page is for people who want to
know exactly what happens, and for developers adding a count.

## Levels

| Level | What is sent | Linked to an account |
|---|---|---|
| `off` | Nothing. The local queue is emptied. | No |
| `anonymous` | Counts and bands under a random install id: tools and features used and how operations ended, timings, error fingerprints, the kind, format and size of datasets; on the website, a browser it asked to update (below). | Never |
| `diagnostics` | The same, plus GPU family and exact channel counts. A level people chose before `standard` existed: still honoured, no longer offered. | Never |
| `standard` (default) | The same, plus first-time milestones, corrections to automatic results, and marker names Plexora does not recognise. The last two have switches of their own. | On a device with a licence |

**The default waits for its notice.** Until the usage notice in the page has
been answered, an install that chose nothing sends what `anonymous` sends. The
first thing the client does is ask the service, with a request that carries no
id, whether the level has to be *chosen* where it is (the EU and EEA, the
United Kingdom, Switzerland, and anywhere the country is not known). There the
notice asks, and closing it chooses nothing; elsewhere it tells. A line printed
in a terminal does not count as an answer.

### What can lower it

The stricter rule wins, whatever chose the level:

1. the test suite; `DO_NOT_TRACK` set to anything but `0`;
   `PLEXORA_TELEMETRY=off`: off;
2. an administrator's policy file: `/etc/plexora/policy.json`,
   `/Library/Application Support/Plexora/policy.json` or
   `%ProgramData%\Plexora\policy.json`, for example
   `{"telemetry": {"max": "anonymous", "feedback": false, "markers": false}}`.
   A file that cannot be read, or has one of these rules outside `telemetry`,
   means off;
3. a pause: the service's for this version, or the person's (7 days, 30 days,
   until turned on);
4. the organisation's ceiling, set by its administrators in the BioCognia
   portal and carried by the licence;
5. the account's preference, set in the portal;
6. `PLEXORA_TELEMETRY=anonymous|diagnostics|standard`, else the choice in
   Settings or `plexora telemetry standard|anonymous|off`;
7. the service's cap for this version.

SCIMAP Pro reads the same choice and the same policy file.

`plexora telemetry status` says which rule is in force and why;
`plexora telemetry preview` prints the next upload exactly as it would be sent;
`plexora telemetry reset` replaces the random install id and drops what was
queued under the old one; `plexora telemetry pause [DAYS]` and `resume`;
`plexora telemetry send` uploads now.

## The account link

An upload never says who holds the licence. At `standard`, on a device with a
licence, a separate request to the BioCognia platform, authenticated by the
licence certificate, records which install id is this device's
(`plexora/telemetry/link.py`). The telemetry service never sees the account.

Leaving `standard`, by anybody's rule, closes that record and **replaces the
install id**, so nothing counted afterwards can be traced through it. If the
request cannot be sent it is kept and tried again at every start, even with
telemetry off. A pause does not unlink. Usage already recorded can be deleted
in the portal.

## The two streams with switches

- **Corrections to automatic results** (`algorithm.decision`). Whether an
  automatic gate, QC finding, region, contrast, mask or cluster name was
  kept, adjusted, replaced or rejected, and by how much as a range
  (`1-5` percent). No threshold, no value. The marker is named only when it is
  one the shipped knowledge base holds, by its id there.
- **Marker names Plexora does not recognise** (`plexora/telemetry/markers.py`).
  Protein panel names only, cleaned and cut to 40 characters, at most 64 per
  dataset, once per dataset. They go to a separate address and are stored
  without the install id: a keyed digest says only that two installs reported
  the same name. People review them; nothing is added to the knowledge base by
  itself. Settings › Usage data › Show names lists what would go.

## Scripted runs

`PLEXORA_AUTOMATION=1`, a CI variable, or a settings folder under the system's
temporary directory marks a run as scripted, and all scripted runs on a machine
share one install id. `plexora telemetry class internal` marks a machine as
BioCognia's own. The service keeps both out of every customer count.

## What is never sent

Images, tables, coordinates or measurements; file, project, dataset, sample,
gene or column names; paths, URLs or query strings; usernames, hostnames, IP
addresses or hardware ids; agent prompts or capability arguments; exception
messages or stack traces; licence tokens or secrets. There is no free-text
field anywhere in the event schema: every value is an enum member, a band label, a
bounded number, a boolean, a nine-bin histogram, or a code identifier / hex
digest matching a strict pattern. The one place a name can leave is the marker
report above. A second check (`plexora/telemetry/redact.py`) drops any event
that still contains a path, URL, address, long hex run or one of this user's
own names. `tests/test_telemetry_privacy.py` runs a session full of personal
strings and asserts none of them reaches the upload.

An agent's call that fails is counted by the tool, a reason code, and the
line of Plexora's own source that turned it away (`agent.refusal`), with
whether the assistant's later calls worked. The sentence it was given, and
everything it had sent, stay on your computer: a column, sample or setting
name an agent wrote is counted as `other`.

Third-party plugin, capability and route names are reported as
`ext:<8 hex of sha256(name)>`: the name is theirs to publish, not ours.

## How it flows

```
browser tab ──POST /telemetry/ingest──▶ local Plexora server ──▶ queue.sqlite ──▶ uploader ──HTTPS──▶ Worker (Cloudflare)
 (aggregate,          every 5 min,        (validates rows,         (hourly        (one thread,
  no URLs kept)       on hide/unload)      folds into the hour)     windows)       5 s timeouts)
data node ── cumulative counts on /node/v1/hello ──▶ primary folds the delta (nodes never upload)
```

- **The tab is a producer only** (`services/telemetry.js`,
  `performanceTelemetry.js`, `errors.js`). It never contacts the service.
  Tile requests are classified by their path's shape into `{path, kind}`
  and the URL is dropped at once; `Server-Timing` on tiles carries the
  server's own read/LUT/encode phases back to it.
- **The server aggregates before it stores** (`plexora/telemetry/client.py`).
  A request thread does an in-memory increment; a writer thread upserts into
  `<data root>/.telemetry/queue.sqlite` every 30 s (rollback journal, not WAL,
  so it works on NFS). The queue is capped at 10 MB and 30 days.
- **One uploader thread** (`uploader.py`) sends closed hourly windows about
  once an hour, gzipped, with an install token obtained by exchanging the
  random install id at `/v1/telemetry/register`. No secret ships with the
  client. Failures back off (1 min to 24 h) and persist; there is never a
  connectivity probe. Uploads go to `config.DEFAULT_ENDPOINT`
  (`https://analytics.plexoraapp.com`) unless `PLEXORA_TELEMETRY_ENDPOINT`
  names another; the test suite empties the default, and release smoke boots
  set `DO_NOT_TRACK`, so neither reaches it.
- **The service** (`backend/`) validates against the same allowlist
  (`backend/vectors/plexora-vectors.json`, generated by
  `scripts/sync_telemetry_vectors.py`), stores one compact row per upload in
  D1, rolls up daily, archives each day to R2 as a verified `.jsonl.gz`
  before purging it, and degrades ingestion before it reaches the Cloudflare
  free-tier limits. A client newer than the deployed service is never
  refused for it: what the service's allowlist does not know is dropped and
  counted (`unknown` in its answer), and the rest is kept. See
  `backend/README.md`.
- **A refusal is visible.** If the service will not register an install,
  `plexora telemetry status`, `plexora telemetry send` and Settings › Usage
  data say so, with the service's status and reason, instead of "never sent".

## A browser the website turns away

The website asks a Chrome or Edge too old for its Python (no JSPI, before
version 137) to update, and stops there: Python never starts, so the
website's own telemetry (which runs in that Python) cannot count it. The
loader sends that one count itself (`client/src/js/services/refusalCount.js`),
to the same service, in the same format, after the message is on screen:

- `POST /v1/telemetry/register` with a random install id that only this
  count uses, then `POST /v1/telemetry/events` with one batch holding one
  row: `site.summary` / `refused`, dims `browser` (`chrome` or `edge`),
  `major` (the browser's major version, 0 to 999) and `os` (`mac`,
  `windows`, `linux` or `other`), `n` 1. The client block says `runtime`,
  `launch_mode`, `deployment` and `install_kind` `web`, `mode` `anonymous`,
  `os`, and the site's version. Nothing else: no user agent string, no
  address, no session.
- At most once per browser per day (UTC), remembered in the site's
  localStorage (`plexora-refused`: the day, the install id, and a pause the
  service set). Where the site may keep nothing there, nothing is sent.
- Sent only when the website's own telemetry would send: never from a build
  without `--telemetry` (`plexora/client/static_build.py`; the hand-deployed
  preview has none), never with Do Not Track or Global Privacy Control,
  never while the service has paused uploads, never when "off" was chosen
  in Settings › Usage data on an earlier visit (the site's IndexedDB
  `plexora-telemetry`), and never when that choice cannot be read. Always
  anonymous.
- The self-check page (`/selfcheck`) sends nothing, as it says.

The service folds it into `performance_rollups` as `site.summary.refused`
(the admin Performance page, split by Browser, Browser version or OS).

## The documentation site

plexoraapp.com counts its own use (`website/lib/count.ts`), apart from
everything above: page views, whether a visit came from a search engine, an AI
assistant, GitHub or PyPI, Plexora, BioCognia, another site or nowhere, which
installer was downloaded, whether the install command was copied, links to the
web app and the account page, searches that found something or nothing, and
pages that do not exist. It sets no cookie, keeps nothing in the browser and
sends no id, no search text, no referring address and no unknown page's
address. Do Not Track and Global Privacy Control turn it off, and only the
published site counts.

`POST /v1/telemetry/site` adds the numbers to the day's totals (`site_day`,
kept 25 months). The service reads the address and the browser's name to
refuse floods and crawlers, and stores neither. So these are views and visits,
never people, and a visit cannot be tied to an install or an account. The admin
Docs site page shows them.

## Adding a count

1. A new thing people do is one line in `plexora/telemetry/catalogue.py`: its
   id (`area.object.verb`), its label, whether it is an `action` or a `run`,
   and whether it makes a day active (`q`) or completes a workflow (`c`). The
   schema, the service's allowlist and the staff console all read it from
   there. Anything else is a field in `plexora/telemetry/schema.py`, with the
   tightest type that works and the least level it belongs to; a new string
   field is almost always an `Enum`.
2. Count it once, where the gesture is committed or the operation ends:
   `telemetry.use(id)`, `with telemetry.running(id, cells=n):`,
   `telemetry.flow(...)`, `telemetry.friction(...)`,
   `telemetry.decision(...)` in Python; `PlexoraTelemetry.use(id)`,
   `useOnce` (a drag), `flow`, `friction` in the page, or `ctx.telemetry` in a
   plugin.
3. Run `python scripts/sync_telemetry_vectors.py` and commit the regenerated
   `backend/vectors/` and `backend/test/fixtures/` files; the Worker's tests
   and `tests/test_telemetry_schema.py` fail on drift.
4. Nothing else. The service only counts what its deployed allowlist knows,
   so it is redeployed whenever the vectors change: by
   `scripts/release.py` before a version is built (`bump`, `all --release`,
   `ci`; `python scripts/release.py telemetry` does it alone), and by
   `backend.yml` on the push to `main`. Until then the new value is dropped
   and counted as `unknown`, never refused. `GET /healthz` names the live
   allowlist (`vectors`, a fingerprint the vectors file also carries).

Never count on a request thread anything but an in-memory increment: no
SQLite, no JSON, no network, no datasource load.

## Licensing never depends on telemetry

The client block still reserves `license_account_id`, `license_id_hash`,
`seat_id`, `machine_id_hash` and `activation_id`; none is ever set. Telemetry
observes licensing (the word `free`, `trial` or `pro`, and the link above).
Nothing in licensing reads telemetry: a licence check works with telemetry
off, and turning telemetry off never affects a licence. The install token is
not a licence of any kind.
