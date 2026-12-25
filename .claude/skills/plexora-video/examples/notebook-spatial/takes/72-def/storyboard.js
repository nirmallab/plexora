// Back to the tissue: each tumor cell to its nearest macrophage, in CRC_35 (Repair deficient). Narration j02. State D1
PV.story({
  duration: 5.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 5.6, { from: -1 }),
  screenPoses: { A: [840, 450, 1.72], B: [800, 485, 1.95] },
  screenCam: [[0, "A"], [5.6, "B"]],
  voice: [[0.5, "j02"]],
  captions: [[0.4, 5.6 - 0.2, "Repair deficient"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => press(UI.view("Image overlay")()), imageUp(DIST), () => press(UI.chip(DIST, 0)()), () => press(UI.opt("Epithelial")()), () => /Each Epithelial/.test(step(DIST)().innerText), () => press(UI.chip(DIST, 1)()), () => press(UI.opt("Macrophage")()), () => /nearest Macrophage/.test(step(DIST)().innerText), () => press(vis("button", /^CRC_04$/)()), () => press(UI.opt("CRC_35")()), () => /in CRC_35/.test(step(DIST)().innerText), imageUp(DIST), () => true, () => true), label: "the tissue", max: 120 }],
  ],
});
