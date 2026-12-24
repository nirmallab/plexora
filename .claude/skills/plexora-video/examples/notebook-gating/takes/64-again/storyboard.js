// Run again with the corrected gates: T cells and B cells are called in every image, then Combine with their types (the
// wait cue cuts the run), and View in tissue pressed. Narration h06 (its end, from the take before) i01 (runs on into
// the next take). State G, the cell types step open
const likely = () => [...document.querySelectorAll(".sm-check-these li")].find((e) => /Likely calls/.test(e.textContent));
const after = () => { const c = step(TYPES)(); return !!c && /v3/.test(c.querySelector(".sm-version")?.textContent || "") && /12 cell types across/.test(c.textContent) && !!c.querySelector(".js-plotly-plot .main-svg"); };
const down = () => { const m = document.querySelector(UI.main); return Math.max(0, m.scrollTop + document.querySelector(".sm-check-these").getBoundingClientRect().top - 420); };
PV.story({
  duration: 14.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 14.2, { from: -1 }),
  screenPoses: { MAP: [955, 600, 1.62], CHECK: [840, 700, 1.8], BTN: [1130, 740, 1.6] },
  screenCam: [[0, "MAP"], [2.2, "MAP"], [3.2, "CHECK"], [6.35, "CHECK"], [7.1, "MAP"], [9.8, "MAP"], [10.8, "BTN"], [14.2, "BTN"]],
  voice: [[8.8, "i01"]],
  tracks: scrollEl(UI.main, [[0, 160], [2.3, down], [6.4, 160], [9.9, down]]),
  cues: [
    [0, { do: "move", to: [1500, 760], dur: 0.05 }], [0.2, { do: "cursor", show: true }],
    [0.2, { do: "ring", sel: UI.heat(["B cell"], ["CD20"]), dur: 1.6, focus: false }],
    [0.4, { do: "ring", sel: UI.heat(["T cell"], ["CD3e"]), dur: 1.6, focus: false }],
    [3.0, { do: "ring", sel: likely, dur: 1.8, focus: false }],
    ...PV.tap(4.8, vis(".sm-check-gate", "Combine with their types"), { move: 1.0 }),
    [6.35, { do: "wait", until: after, label: "combined", max: 200 }],
    [7.2, { do: "move", to: [1500, 860], dur: 0.8 }],
    ...PV.tap(12.0, vis(".sm-view-tissue"), { move: 0.9, press: true }),
  ],
});
