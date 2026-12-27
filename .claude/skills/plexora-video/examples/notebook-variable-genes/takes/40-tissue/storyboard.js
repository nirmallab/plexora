// PIGR on the image, then the cell types in the same place. Narration d01 d02. State K1, the image chosen off film
const ready = drive(...showGene("Healthy_B", "PIGR"), pressed(UI.seg(/^Filled$/)), () => true);
const page = scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]), near = wheelIn(1.6, 3.2, 4, 0.62, 0.12);
PV.story({
  duration: 28.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 28.6),
  screenPoses: { ALL: [950, 480, 1.45], IMG: [860, 440, 1.6] },
  screenCam: [[0, "ALL"], [1.6, "ALL"], [3.0, "IMG"], [15.6, "IMG"], [16.8, "ALL"], [28.6, "ALL"]],
  voice: [[0.5, "d01"], [14.1, "d02"]],
  tracks(s) { page(s); near(s); },
  cues: [
    [0.02, { do: "wait", until: ready, label: "PIGR", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 900], dur: 0.05 }],
    ...PV.tap(17.0, UI.seg(/^Cell types$/), { move: 0.9 }), [18.3, { do: "wait", until: () => /Epithelial cell/.test(step(GENES)().innerText), label: "the cell types", max: 60 }], [18.5, { do: "move", to: [1240, 900], dur: 0.7 }],
    [19.0, { do: "ring", sel: UI.item(/^Epithelial cell/), dur: 3.0, focus: false }],
  ],
});
