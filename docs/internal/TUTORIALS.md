# Guided Tutorials: how they work and how to write one

Help > Guided Tutorials lists every walkthrough in Plexora. A tutorial points at the real controls with a
spotlight, explains why each step matters, and waits while the user does it. This page is for anyone
adding one, core or plugin.

## Pieces

| Piece | Where | Role |
|---|---|---|
| Content | `plexora/tutorials/*.yaml` (core); `plexora/plugins/<p>/tutorials/*.yaml` (a plugin's) | The tutorials, as data |
| Server | `plexora/server/tutorials.py`, routes in `server/routes/tutorial_routes.py` | Validate, resolve for the page, store progress in `settings.json["tutorials"]` |
| Shared | `plexora/api/guides.py` | Checker plumbing and the per-guide progress op log (also used by the Analyze notebook's guide) |
| Engine | `client/src/js/services/guideEngine.js`, `guidePlacement.js`, `views/guideOverlay.js`, `services/guide.js` | Steps, spotlight, card (shared with the notebook's guided analysis) |
| App layer | `client/src/js/services/tutorials.js` (`PlexoraTutorials`) | Provider, hosts, facts, events, reveal, offers, entry points |
| Browser | `client/src/js/views/tutorialBrowser.js` | Help > Guided Tutorials (loaded on first use) |

The Analyze notebook's guided analysis (`plugins/scimap/guides/`) is separate content on the same engine.

## A plugin ships its own

1. Put YAML files in `plexora/plugins/<p>/tutorials/`.
2. Name the directory in the descriptor: `tutorials=(str(Path(__file__).parent / "tutorials"),)`.
3. Give the controls you point at a `data-guide="<p>.<name>"` attribute (in the panel template, or set by
   the JS that builds them).
4. If a step should complete when something happens, dispatch an event from your JS
   (`window.dispatchEvent(new CustomEvent("plexora:<p>-<what>", {detail}))`) or register a fact.

Core never names a plugin. A plugin's tutorial may point only at its own `<p>.*` names and core's.

## Schema

```yaml
id: gating.thresholding      # <owner>.<name>; owner is the plugin name, or core
title: Gate a marker
summary: One or two plain sentences.
level: feature               # start | feature | advanced: the browser's three shelves
version: 1                   # raise when the steps change meaningfully (shown as "Updated"; never re-offered)
minutes: 6
icon: sliders                # Font Awesome 7 name (no fa- prefix)
order: 20                    # within the shelf
tool: gating                 # this tool's first open offers the tutorial; its card gets a compass button
page: viewer                 # host the steps default to (home | viewer | samples | settings | <p>.<page>)
listed_when: {plugin: gating}            # not listed at all when false
requires: {data: {table: true}}          # listed but not startable when false; the reason is shown
questions: ["How do I gate a marker?"]   # how users ask for it (search, Plexora AI)
related: [qc.quality-control]            # offered on the end card, never started by themselves
docs: [{label: Thresholding, path: tools/thresholding}]   # path under plexoraapp.com/docs/, or url
about:                                   # a tool's tutorial opens with this card (views/tutorialAbout.js),
  picture: threshold                     # threshold|classifier|qc|regions|explorer|figure|video|transcripts|bins|licence
  purpose: "What the tool is for, in one or two sentences."   # <= 320 characters
  notes: ["A note on using it well."]   # at most 4, each <= 200 characters
video: {youtube: Nd2Mxzo80D4, seconds: 402, start: 264, thumbnail: gating.jpg}
                                         # optional: the card plays it; `start` (seconds) points into a longer
                                         # video; the thumbnail (640x360 .jpg) sits beside this YAML
parts: {cluster: 82, name_groups: 293}    # optional, with a video: what it covers and where each starts, in
                                         # seconds. A compass asks for `<owner>.<part>` (PlexoraTutorials.openPart)
listed: false                            # optional: never in the browser or search (a helper started by code)
end: quiet                               # optional: finishing opens nothing (default `list`: the tutorials list)
stages:
  - id: read
    title: Read the distribution
    when: {data: {segmentation: true}}   # stage dropped when false
    steps:
      - id: slider
        title: Move the gate             # optional: only when the highlighted control is not enough
        host: viewer                     # optional; default the tutorial's page
        target: {guide: gating.slider}   # or {anchor: channels.slider}; `opens: below|above` for a popover;
                                         # `point: start|middle|space` where the tap pointer presses (space: a
                                         # row's empty part, when its name does something else)
        reveal: ["tool:gating", "gating.threshold"]   # opened on the way in
        prefer: right                    # card side, a hint
        text: Drag the handle to set the gate. {mod} reads ⌘ or Ctrl.   # one or two sentences, <= 160 chars
        variants:                        # the first that holds replaces text
          - when: {backend: website}
            text: ...
        complete: {event: "plexora:gate-changed", detail: {marker: "CD3"}}
        skip: sample                     # what Skip does besides moving on (core: sample; a plugin's <p>.<name>)
        writes: true                     # the card says doing this step saves a change
        docs: [...]
        questions: [...]
  - id: more
    include: core.layers-display#histogram   # a stage from another tutorial (advanced workflows)
```

### Predicates (closed vocabulary)

`all`, `any`, `not`; `data: {table, segmentation, markers, volume, time, on_node: bool, image: [kinds],
layers: [modality], channels: {min}}`; `project: bool`; `backend: desktop|website|server`; `remote:
bool`; `entitlement: "<grant>"`; `plugin: <name>`; `tool: <name>` (offered for this project).

### Completing a step

| `complete:` | Done when | Card button |
|---|---|---|
| (none) | the user presses Next (a reading step) | Next |
| `{on: click}` / `input` / `open` | the user clicks (or edits) the target | Skip until done |
| `{event: "plexora:<name>", detail}` | that window event fires while the step is current (`NAME` in capitals: a core ChannelList event on the body) | Skip until done, then moves on by itself |
| `{fact: "<ns>.<name>"}` | the named fact is true; also already-true when the tutorial starts, so the step is skipped | Skip until done |

A step that waits for an action shows a tapping pointer on its control after a few seconds of nothing
happening. Skip moves on; with `skip:` it also runs that fallback (`sample` opens the example image and the
tour carries on in its viewer). A plugin registers its own with `PlexoraTutorials.reveal("<p>.<name>", fn)`.

Core events a step can wait for: `plexora:viewport-moved`, `plexora:channel-selected`,
`plexora:channel-stepped`, `plexora:channel-toggled {on}`, `plexora:channel-added`, `plexora:channel-marker-changed {index, name}`, `plexora:requirements-shown {tool, datasource}`, `plexora:requirements-closed {saved}`, `plexora:tool-shown {name}`, `plexora:tool-hidden {name}`,
`plexora:cell-mode-changed`, `plexora:bookmarks-changed`, `plexora:layer-ready`, `BRUSH_MOVE`,
`COLOR_TRANSFER_CHANGE`, `CHANNELS_CHANGE`, `CURVE_CHANGE`; plus any `plexora:*` a plugin dispatches.

Core facts: `viewer.open`, `viewer.moved`, `cells.shown`, `bookmarks.any`, `sidebar.open`. A plugin adds its
own from its JS, guarded because its script can load before or after core's:

```js
const t = window.PlexoraTutorials;
if (t) t.fact("roi.any", () => store.regions().length > 0);
```

### Targets

`{guide: "<ns>.<name>"}` finds `[data-guide="<ns>.<name>"]`. `{anchor: "<ns>.<name>"}` looks the name up in
an anchor table: core's is `CORE_ANCHORS` in `services/tutorials.js`; a plugin adds its own with
`PlexoraGuide.anchors("*", {"<p>.<name>": "<selector>" | (target, ctx) => element})` (from a script
that runs after `PlexoraGuideReady`). Prefer `data-guide` in templates; use anchors for markup that
script builds. Never a bare CSS selector in YAML. A target not on screen leaves the card with a "Show
me" row; Next always works.

### Reveal

Core: `tool:<name>`, `sidebar`, `layer:<id>` (`__image__` for the image card), `menu:<file|tools|view|help>`,
`histogram`, `minimap`, `bookmarks`, `sample` (the example folder -- image, cell mask, cell table,
markers.csv -- downloaded and unpacked into `<data>/Example data/exemplar-001/`, where the home page's Browse
opens during a tutorial), `browse` (the home page's file browser, if it is not open), `swatch` (the
selected channel's colour picker, open), `license:<connect|key|file>` (Settings > Account, with that way of
adding a licence selected).

## The example data

`plexora/samples.py` pins two files per sample, hosted at `assets.plexoraapp.com/samples/<id>/v1/`: the
example folder's zip (desktop and server: unpacked, then opened with Folder > Browse > Use Folder, or
imported for the user when they press Skip) and the same project as one `.plexora` file (the website,
which cannot browse a local folder). Build them with `tools/samples/build_exemplar_folder.py` and
`tools/samples/build_exemplar.py`; a rebuild gets a new `v2/` path and new pins. A plugin registers `<p>.<name>` with
`PlexoraTutorials.reveal("<p>.<name>", async () => {...})`.

## Writing

Onboarding is light contextual guidance, not a documentation page: the highlighted control does the
teaching, the card says what to do.

- One action per step, in one or two short sentences (the checker refuses more than two, or over 160
  characters). No Why / Do this / Next: the card has no headings.
- No title when the highlighted control already says what it is.
- Say why only when it is not obvious ("This changes the display only, never your data.").
- Do not repeat what the interface shows. No lists, no jargon. Bold the controls.
- Plain and factual; no exclamation marks, no claims about speed or ease.
- Scientific steps keep the one caution that matters (a gate goes in the valley; check it on the tissue),
  written against the tool's own help text and `plexora/ai/skills/*`.
- A tutorial never writes the user's data by itself. A step that asks the user to save something has
  `writes: true`.
- Keep `start` tutorials to essentials; put depth in `feature` and `advanced`.

## Offers and progress

- The first viewer visit of a new user offers `core.getting-started`; the first open of a tool offers its
  `tool:` tutorial; the first visit of a page offers its `page:` tutorial (not the viewer's). An offer is a
  small card (Start / Not now / Don't show again), shown once, one per page, never over a dialog or a
  running tutorial, never when the switch (Settings > Tutorials, or the browser's foot) is off.
- Someone who had projects before tutorials existed gets a one-time note pointing at Help > Guided
  Tutorials instead of the first-run tour.
- Progress is per user in `settings.json["tutorials"]`: each tutorial's status, step marks and version;
  what was offered, turned off, seen. Settings > Tutorials resets it.

## Checking

- `python -c "from plexora.server import tutorials; print(tutorials.validate_all())"` lists every error
  (with an app for plugin tutorials: `tests/test_tutorials.py` builds one).
- `tests/test_tutorials.py` checks every target, fact, event, reveal and docs path exists.
- Walk the tutorial in the running app before calling it done.

## About cards and the first questions

A tool's tutorial with `about:` or `video:` opens with a centred card (its video, or else a picture; what
the tool is for; a few tips folded under "Tips"):
as the first-open offer (Show me how / Not now / Don't show again) and before a start from the browser,
the tool menu or an entry button -- not on a resume, except from a compass, which always opens it.

A video is the guide's own YouTube upload. Its thumbnail ships with Plexora (`GET /tutorials/<id>/thumbnail`),
so nothing reaches YouTube until Play; the player is youtube-nocookie.com's, allowed by the website's CSP
(`static_build.CSP`) and the desktop app's navigation guard (`desktop/src-tauri/src/windows.rs`). Adding a
video to a tutorial, a plugin's included, needs only the `video:` line and the thumbnail. Compasses that open
a card: each tool card's header, the channels card (`core.getting-started`), the home page's Guide and the
import dialog (`core.import`); Help > Guided Tutorials has Watch on every row with a video.

A tutorial with `video:` may leave out `stages`: a video with no in-app tour yet. Its
card has no Show me how, its row has Watch only, a start (a compass, Plexora AI) shows the card, and no other
tutorial may include it. The catalogue and `resolve` say `tour: false`. A tour is added later as `stages`.

One video can serve several tools: `parts` says where each starts. The page knows them at render
(`flaskVariables.tutorials.index.parts`); `PlexoraTutorials.part("scimap.cluster")` says whether a video covers a
tool, and `openPart(name, {title, purpose, notes, onStart})` opens the card there in the tool's own words, with
Show me how when `onStart` is given. The Analyze notebook works this way (`scimapGuide.js` `compass`): each tool's
row, each guided step, the library's cards, the ROIs, Subsets and View data sheets, the sidebar heading, and Guide
in a step's menu. A new notebook video is a YAML and a thumbnail in `plugins/scimap/tutorials/` with
`level: analysis` and its `parts`; no code.

Settings > Tutorials > Show the guide icon turns every compass off (`settings.json` `guide.icons`, op `icons`):
`<html data-guide-icons-off>` hides `.plx-guide-icon`. Give a new compass that class. Help and the step menu stay.

`core.tool-setup` (unlisted, `end: quiet`) walks a
first-time user through the "Before this tool can open" form the first time it appears
(`plexora:requirements-shown`), ends with it when the form is closed, and hands on to the tool and its own
tutorial.
