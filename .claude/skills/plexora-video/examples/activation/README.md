# How to activate Plexora and SCIMAP Pro (narrated tutorial)

This folder rebuilds the narrated activation video from nothing, with the skill's kit
(`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in
`ui.js` or in the take's storyboard and render again.

```bash
PLEXORA_PYTHON=<plexora env python, with scimappro installed> \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only | --apps-only
  bash build.sh <work dir> --only 21-settings-key 40-cli   # re-record these, then re-join
```

Output in the work dir: `Plexora-Activation-1080p.mp4`, a `-720p.mp4` send copy and a
`.vtt` of the narration. Needs the `biocognia-platform` checkout beside plexora
(`BIOCOGNIA_PLATFORM`), with its `node_modules` (wrangler, esbuild).

Made on 2026-12-22. 3:30; chapters (YouTube): 0:00 Intro, 0:14 Copy your key, 0:28
Activate in Settings, 1:07 Sign in instead, 1:40 Command line, 2:19 Offline file, 3:18 End.
The final (DSF 3) took about 55 minutes, most of it per-take start-up (fresh browser,
the scratch server's first SCIMAP status, `wrangler dev`).

## The one rule: the real licences are never touched

The machine that films usually holds the owner's real Plexora and SCIMAP Pro licences, and
Settings > Account shows their real name and email. So:

- `serve.sh` starts a scratch Plexora on :8791 (`PV_PORT`) with `HOME=<work>/home` and
  **without** `BIOCOGNIA_DIR`, `BIOCOGNIA_TOKEN`, `PLEXORA_LICENSE_FILE`,
  `SCIMAPPRO_LICENSE_FILE`: the shared store is `$HOME/Library/Application Support/biocognia`,
  so both products start unlicensed. `BIOCOGNIA_SERVER=http://127.0.0.1:9` and
  `PLEXORA_FEATURES_URL=off`: it cannot reach the real platform. (Its HOME is new each
  build, so matplotlib rebuilds its font cache: the first app take waits a minute or two.)
- Every Free -> Pro change on screen is a stub (`stubs.mjs`) serving payloads that the real
  code produced against a stand-in platform (`capture.py`). Nothing is activated anywhere.
- `stubs.mjs` aborts every request that is not to 127.0.0.1, and `window.open` is a no-op
  (Connect opens the browser).
- Before and after: `stat -f %m` the real `.../biocognia/{plexora,scimappro}/license.json`;
  they must not change (the owner's own running Plexora may refresh them on its own clock:
  compare against its log if they do).

## Story

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-intro | (scene) | title; a key chip per product; the five steps | a01-a03 |
| 10-email | Copy your key | mail reader, the Plexora seat email (real template, demo key); select the key, ⌘C | b01-b03 |
| 20-home | Settings | Home; File > Settings (pressed, not clicked: it navigates) | c01 |
| 21-settings-key | Settings | Account > Licence key tab; paste; Activate; plan card Free -> Pro | c02-c06 |
| 22-email-scimap | Settings | the SCIMAP Pro email; copy its key | c07 |
| 23-settings-scimap | Settings | SCIMAP Pro card: paste, Activate -> Pro | c08-c10 |
| 30-connect | Sign in | Connect tab; Connect; the code | d01-d02 |
| 31-signin | Sign in | portal sign-in page (real, local) | d03 |
| 32-approve | Sign in | the activation page; Approve (real: the local portal approves the code) | d04-d06 |
| 33-connected | Sign in | Settings: Pro, the account card, the SCIMAP Pro seat added | d07-d08 |
| 40-cli | Command line | terminal: conda create / activate, pip install scimappro, both `license activate`, both `license status` | e01-e07 |
| 50-offline | Offline file | Offline file tab and its help | f01-f02 |
| 51-fingerprint | Offline file | terminal: `plexora license fingerprint --out fp.json`, `scimappro license fingerprint --out device.json` | f03-f04 |
| 52-licenses | Offline file | portal Licences: each seat's "Offline licence file" fold, upload, "Get licence file" (real) | f05-f08 |
| 53-install | Offline file | Settings: choose the .bioc, Install -> Pro (offline); SCIMAP card "Licence file" | f09-f12 |
| 90-end | (scene) | "One key per product." -> logo card | z01 |

## What is real and what is not

- **Real:** the Settings page and the SCIMAP Pro card (scratch server); the portal pages
  (`portal.sh`: biocognia-platform's bioc-core Worker under `wrangler dev`, local D1, dev
  secrets, seeded by `portal_seed.py` with Alex Rivera / alex@example.org / team "Example
  Lab", one seat per product, a pending code for "macOS computer"); the emails (rendered by
  the platform's own `mailKey` / `htmlOf`, `scenes/mail_render.ts`); every CLI line printed
  (`capture.py` runs the real `plexora license ...` / `scimappro license ...` against
  `biocognia.testing.FakeService` + `Issuer` in a temp `BIOCOGNIA_DIR`).
- **Stubbed** (`stubs.mjs`): `/license/status`, `/settings/license/{activate,install,connect,
  connect/poll,account}`, `/plugins/scimap/api/licence/*` and the licence part of
  `/plugins/scimap/api/status`; `/ai/v1/balance` (0 credits, a placeholder).
- **Trimmed:** conda and pip output (marked `…`). The terminal and mail reader are neutral
  pages (`scenes/term.html`, `scenes/mail.html`), not look-alikes of real apps.
- **Rewritten:** the masked key suffix on the portal's Licences page (the seeded seats have
  random keys; the emails show the demo keys), the env id in the offline file name, and the
  scratch HOME in `/settings` HTML/JSON (shown as `/Users/alex`).

## UI the takes use

`ui.js` names them. Settings: rail `#settings_rail [data-section="license"]`; plan card
`#settings_license_card`; account card `#settings_account`; SCIMAP card
`#settings_scimap_card` (parts `[data-part=key|activate|file|check|remove]`, the file input
inside `.license-product-file`) in `#settings_license_products`; tabs
`.license-switch-option[data-license-mode=connect|key|file]`; `#settings_license_key`,
`#settings_license_activate`, `#settings_license_connect`, `#settings_license_install`.
Portal: `input[name=email]`, `#signin`, Approve
`button[data-action="/portal/api/activation/approve"]`, seat cards `.p-lic` (0 Plexora,
1 SCIMAP Pro), fold `button.p-more`, `.p-offline-body input[type=file][name=report]`,
"Get licence file", `#flash`.

## Traps

- `/settings` alone opens the Data panel, which shows paths: open `/settings#license`.
  The scratch HOME still appears in other panels' HTML, hence the scrub route; it calls
  `route.fallback()` for `/settings/license/*`, because Playwright gives the last-registered
  route priority and would otherwise shadow those stubs.
- Do not set `PLEXORA_DATA_PATH` / `PLEXORA_LIBRARY_PATH` for the scratch server: Settings
  then shows "set by environment" notices. The default data root under the scratch HOME
  is fine (`serve.sh` writes `licence_switches.json` there).
- Settings and Home have no `__plexoraReady`: `ready` is a polling promise
  (`new Promise(r => { const f = () => cond ? r(1) : setTimeout(f, 100); f(); })`); the
  browser clock runs during `ready`.
- `files` cue paths are relative to the take dir (`takes/<T>/`): `../../capture/...`.
- `wrangler dev` hands the Worker the first route's host (api.biocognia.com) and the Worker
  308s to https: pass `--local-upstream 127.0.0.1:8799` and the `*_BASE_URL` vars.
- Takes 30-33 share one device code (portal.json): record them together; 32 approves it,
  so a retry needs a fresh portal (`build.sh` does both). 52 needs seats with no device
  yet: `build.sh` restarts the portal before it.
- Kokoro (espeak) says "SCIMAP" as "sih-map": the script spells "Sky-map", `join.py`'s
  `WRITTEN` maps it back for the captions, as it does "account dot biocognia dot com" and
  "dot B I O C".
- The portal's CSP allows only hashed inline styles, so the kit's overlay style tag is
  refused ("page.addStyleTag: Applying inline style violates ..."): `stubs.mjs` serves
  portal pages without the header, for every portal take (signed in or not).
- Under `wrangler dev` the portal answers every browser POST that carries an Origin with
  403 "Cross-origin requests are not accepted." (the Worker sees the route host, not
  127.0.0.1). `route.continue` cannot drop Origin (the browser puts it back): `stubs.mjs`
  fetches `/portal/api/*` itself without one and fulfils with the answer.
- A hand-installed offline file reads back as `source: "cache"` (biocognia
  `state_for_certificate(..., source="cache")`): `plexora license status` says "From:
  connected on this device" and "Last checked: never". Settings used to ask for the
  account and show "Signed in" over a "could not reach" error; since plexora 7bc8951c an
  offline file (`validity.renew == "file"`) says "This licence came from an offline file".
- Poses at zoom 1.75 on a Settings card: centre x 1265 (the card spans page x 743-1429,
  the rail's text ends at ~700), or the rail is cut mid-word.
- An element inside a shadow root (the mail scene's email) hit-tests as its host, which
  `covered()` in `pv.js` once took for "covered": its ring never drew. Fixed in the kit.
- `[hidden]` loses to `display:flex` in the mail scene: `.read .empty[hidden]{display:none}`.
