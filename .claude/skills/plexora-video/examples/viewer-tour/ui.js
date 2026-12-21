// Shared by every app take of the viewer tour (stage_take.sh puts it in front
// of each take's storyboard). Cursor targets for the real viewer, found by the
// labels and classes the viewer builds (README lists them); a function that
// returns a page point [x, y] is a target too (pv.js centreOf).
const UI = {
  card: () => document.querySelector('[data-layer-card="__image__"]'),
  rows: () => [...document.querySelectorAll('[data-layer-card="__image__"] .channel-slot[data-slot]')],
  // the channel row showing this marker
  row: (name) => UI.rows().find((r) => r.querySelector(".marker-combobox-input")?.value === name),
  // a point on the row's empty middle: a row click selects it; the name is a search box
  rowBody: (name) => () => {
    const r = UI.row(name)?.getBoundingClientRect();
    return r ? [r.left + r.width * 0.58, r.top + r.height * 0.5] : null;
  },
  inRow: (name, sel) => () => UI.row(name)?.querySelector(sel),
  swatch: (title) => () => document.querySelector(`.color-swatch-popover.is-open .color-swatch-option[title="${title}"]`),
  option: (value) => () => document.querySelector(`.marker-combobox-option[data-value="${value}"]`),
  menuButton: () => document.querySelector('[data-layer-card="__image__"] .layer-card-menu'),
  // the open menu's item (a closed menu can stay in the page, hidden: take the visible one)
  menuItem: (label) => () => [...document.querySelectorAll('.plx-menu [role^="menuitem"]')]
    .filter((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0)
    .reverse().find((e) => (e.getAttribute("aria-label") || e.innerText || "").trim().startsWith(label)),
  // the contrast bar's handle for `which` ("lo" | "hi") at its current value, or
  // at `value` (raw units) on the slider's log scale
  handle: (which, value) => () => {
    const bar = document.querySelector("#channel_contrast");
    const t = bar?.querySelector(".plx-slider-track")?.getBoundingClientRect();
    if (!t) return null;
    let f;
    if (value == null) {
      f = +getComputedStyle(bar.querySelector(".plx-slider")).getPropertyValue(which === "lo" ? "--plx-lo" : "--plx-hi");
    } else {
      const n = bar.querySelector("#channel_contrast_min");
      const lo = Math.log(+n.min || 1), hi = Math.log(+n.max || 65535);
      f = (Math.log(value) - lo) / (hi - lo);
    }
    const thumb = 14;                                   // native range thumb: centre travels inside the track
    return [t.left + thumb / 2 + f * (t.width - thumb), t.top + t.height / 2];
  },
  // the starting rows of a take: name, colour, raw window, on/off; then which row is selected
  async channels(h, list, selected = 0) {
    await h.sb.applyLaunchChannels(list.map(([name, color, range, on = true]) =>
      ({ name, color: color || undefined, range: range || undefined, enabled: on })), { silent: true });
    h.sb.selectSlot(selected, { enable: false });
  },
};

// a real drag: to the start, press, carry to the end, let go
function drag(t, from, to, { move = 0.8, carry = 1.1 } = {}) {
  return [[t, { do: "move", to: from, dur: move }],
          [t + move + 0.15, { do: "down" }],
          [t + move + 0.25, { do: "move", to, dur: carry }],
          [t + move + 0.3 + carry, { do: "up" }]];
}

// A drag of a contrast-bar handle. Chrome drops a native range drag when the
// recorder takes its screenshot, so the handle would not move: instead, while
// the press is held, the handle follows the cursor through the slider's own
// path -- its <input type=range> gets the value under the cursor and an
// "input" event each frame, a "change" on release -- which is what a drag sends.
// Returns the cues; slide.track(s) goes in the story's tracks().
function slide(t, which, toValue, { move = 0.7, carry = 1.1 } = {}) {
  const t0 = t + move + 0.15, t1 = t0 + 0.1 + carry;
  const spans = (slide.spans = slide.spans || []);
  spans.push([t0, t1 + 0.02, which]);
  return [[t, { do: "move", to: UI.handle(which), dur: move }],
          [t0, { do: "press" }],
          [t0 + 0.1, { do: "move", to: UI.handle(which, toValue), dur: carry }]];
}
slide.track = (s) => {
  const span = (slide.spans || []).find(([a, b]) => s >= a && s <= b);
  const bar = document.querySelector("#channel_contrast");
  if (!bar) return;
  if (!span) {
    if (slide.held) { slide.held.dispatchEvent(new Event("change", { bubbles: true })); slide.held = null; }
    return;
  }
  const input = bar.querySelector(span[2] === "lo" ? ".plx-slider-input.is-low" : ".plx-slider-input.is-high");
  const r = bar.querySelector(".plx-slider-track").getBoundingClientRect();
  const thumb = 14, x = PV.state.cur[0];
  const f = Math.max(0, Math.min(1, (x - r.left - thumb / 2) / (r.width - thumb)));
  input.value = String(Math.round(f * Number(input.max || 1000)));
  input.dispatchEvent(new Event("input", { bubbles: true }));
  slide.held = input;
};

// the corner chapter label: "Viewer tour · <chapter> · k of 9"
function hud(chapters, duration) {
  return { label: "Viewer tour", from: chapters[0][0] - 0.5, to: duration + 5, total: 9,
           chapters: chapters.map(([t, , name]) => [t, name]),
           progress: (s) => { let k = 0; for (const [t, n] of chapters) if (s >= t) k = n; return k; } };
}

// The look the tour builds up, in raw 16-bit units (README: windows from C34's own percentiles)
const HOECHST = ["Hoechst", "#3a5596", [2000, 14000]];
