// The opposite: CD8 T cells and tumor, in CRC_22. Narration e03. State J1, the overlay opened off film
const opened = drive(() => press(UI.view("Image overlay")()), () => imageUp(INTER)() && !!UI.chip(INTER, 1)(), () => press(UI.side("Image")()), () => { const e = UI.opt("CRC_22")() || UI.item(/^CRC_22$/)(); return !!e && press(e.closest("button, .sm-ui-opt") || e); }, () => /in CRC_22/.test(step(INTER)().innerText),
  () => press(UI.chip(INTER, 0)()), () => press(UI.opt("CD4 T cell")()), () => press(UI.chip(INTER, 1)()), () => press(UI.opt("CD8 T cell")()), () => /CD4 T cell next to CD8 T cell/.test(step(INTER)().innerText),
  () => { const b = UI.acc("Data")(); if (b.getAttribute("aria-expanded") === "true") press(b); return true; }, () => imageUp(INTER)());
PV.story({
  duration: 18.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 18.6, { from: -1 }),
  screenPoses: { PICK: [800, 330, 1.75], IMG: [880, 470, 1.75], PALE: [1040, 335, 3.0] },
  screenCam: [[0, "PICK"], [5.8, "PICK"], [7.0, "IMG"], [10.4, "IMG"], [11.6, "PALE"], [18.6, "PALE"]],
  voice: [[0.5, "e03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    [0.02, { do: "wait", until: opened, label: "the overlay", max: 120 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1100, 520], dur: 0.05 }],
    ...PV.tap(1.0, UI.chip(INTER, 0), { move: 0.7, ring: false }), ...PV.tap(2.2, UI.opt("CD8 T cell"), { move: 0.6, ring: false }),
    ...PV.tap(3.3, UI.chip(INTER, 1), { move: 0.6, ring: false }), ...PV.tap(4.4, UI.opt("Epithelial"), { move: 0.6, ring: false }),
    [5.6, { do: "wait", until: () => /CD8 T cell next to Epithelial/.test(step(INTER)().innerText) && imageUp(INTER)(), label: "the pair", max: 60 }],
    [5.7, { do: "move", to: [1240, 900], dur: 0.8 }],
    [7.6, { do: "ring", sel: UI.text(INTER, /^\d+ of \d+ CD8 T cell next to Epithelial/), dur: 3.0, focus: false }],
  ],
});
