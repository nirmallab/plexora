// The pale one: CRC_23. Narration e06 e07. State D1, the overlay opened off film on CRC_34
const opened = drive(() => !!UI.view("Image overlay")(), () => press(UI.view("Image overlay")()), () => imageUp(DIST)() && !!UI.chip(DIST, 1)(), () => { const b = UI.acc("Data")(); return b.getAttribute("aria-expanded") === "true" || (press(b), false); }, () => press(UI.side("Image")()), () => { const e = UI.opt("CRC_34")() || UI.item(/^CRC_34$/)(); return !!e && press(e.closest("button, .sm-ui-opt") || e); }, () => /in CRC_34/.test(step(DIST)().innerText),
  () => press(UI.chip(DIST, 0)()), () => press(UI.opt("CD8 T cell")()), () => press(UI.chip(DIST, 1)()), () => press(UI.opt("Epithelial")()), () => /Each CD8 T cell colored by its distance to the nearest Epithelial/.test(step(DIST)().innerText), () => imageUp(DIST)());
PV.story({
  duration: 21.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 21.0, { from: -1 }),
  screenPoses: { SIDE: [1130, 400, 1.3], IMG: [880, 470, 1.75], NEAR: [880, 470, 3.2] },
  screenCam: [[0, "SIDE"], [4.4, "SIDE"], [5.6, "IMG"], [8.6, "IMG"], [10.2, "NEAR"], [15.0, "NEAR"], [16.4, "IMG"], [21.0, "IMG"]],
  voice: [[0.5, "e06"], [15.4, "e07"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    [0.02, { do: "wait", until: opened, label: "the overlay", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 900], dur: 0.05 }],
    ...PV.tap(0.8, UI.side("Image"), { move: 0.8 }), ...PV.tap(2.4, UI.opt("CRC_23"), { move: 0.7, ring: false }),
    [4.0, { do: "wait", until: () => /in CRC_23\./.test(step(DIST)().innerText) && imageUp(DIST)(), label: "the image", max: 120 }],
    [4.2, { do: "move", to: [1240, 900], dur: 0.8 }],
  ],
});
