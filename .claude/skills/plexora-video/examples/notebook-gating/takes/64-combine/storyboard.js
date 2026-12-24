// Run again with the corrected gates: B cells and dendritic cells by their markers, then Combine with their types (the
// wait cue cuts the run), and View in tissue pressed. Narration h07 i01 (i01 runs on into the next take). State F, the cell types step open
const likely = () => [...document.querySelectorAll(".sm-check-these li")].find((e) => /Likely calls/.test(e.textContent));
const after = () => { const c = step(TYPES)(); return !!c && /v3/.test(c.querySelector(".sm-version")?.textContent || "") && /17 groups/.test(c.textContent) && !!c.querySelector(".js-plotly-plot .main-svg"); };
PV.story({
  duration: 15.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 15.4, { from: -1 }),
  screenPoses: { MAP: [955, 640, 1.62], CHECK: [840, 760, 1.8], BTN: [1130, 790, 1.6] },
  screenCam: [[0, "MAP"], [3.4, "MAP"], [4.4, "CHECK"], [7.65, "CHECK"], [8.4, "MAP"], [11.6, "MAP"], [12.6, "BTN"], [15.4, "BTN"]],
  voice: [[0.5, "h07"], [11.3, "i01"]],
  tracks: scrollEl(UI.main, [[0, 160], [3.5, 596], [7.7, 160], [11.6, 596]]),
  cues: [
    [0, { do: "move", to: [1500, 760], dur: 0.05 }], [0.2, { do: "cursor", show: true }],
    [0.9, { do: "ring", sel: UI.heat(["B cell"], ["CD20L"]), dur: 2.0, focus: false }],
    [1.3, { do: "ring", sel: UI.heat(["Dendritic cells"], ["CD11c"]), dur: 1.8, focus: false }],
    [4.4, { do: "ring", sel: likely, dur: 1.8, focus: false }],
    ...PV.tap(6.2, vis(".sm-check-gate", "Combine with their types"), { move: 1.0 }),
    [7.65, { do: "wait", until: after, label: "combined", max: 200 }],
    [8.6, { do: "move", to: [1500, 860], dur: 0.8 }],
    ...PV.tap(13.4, vis(".sm-view-tissue"), { move: 0.9, press: true }),
  ],
});
