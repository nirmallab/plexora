// The macrophages by their PD-L1 over the stain, then by their distance. Narration f02 f03 f04. State G1, the image chosen off film
const ready = drive(() => !!UI.view("Image overlay")(), pressed(UI.view("Image overlay")), () => !!UI.side("Image")(), ...chosen(UI.side("Image"), "CRC_16"), ...chosen(UI.side("Marker"), "PD-L1"), ...chosen(UI.side("In cells"), "Macrophage"),
  pressed(UI.seg(/^Marker$/)), said(/PD-L1 in Macrophage/), imageUp(GRAD), pressed(UI.seg(/^Filled$/)), () => true);
PV.story({
  duration: 30.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 30.6, { from: -1 }),
  screenPoses: { ALL: [900, 460, 1.45], IMG: [835, 480, 1.7], RIGHT: [920, 640, 2.9], TUMOR: [780, 430, 2.5] },
  screenCam: [[0, "ALL"], [2.4, "ALL"], [3.6, "IMG"], [6.4, "IMG"], [7.4, "ALL"], [10.6, "ALL"], [11.8, "IMG"], [14.4, "IMG"], [15.6, "RIGHT"], [18.6, "RIGHT"], [20.0, "TUMOR"], [24.6, "TUMOR"], [26.0, "IMG"], [30.6, "IMG"]],
  voice: [[0.5, "f02"], [6.9, "f03"], [18.0, "f04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the image", max: 300 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    ...PV.tap(6.9, UI.seg(/^Distance$/), { move: 0.8 }), [8.4, { do: "wait", until: said(/Distance to Epithelial/), label: "distance", max: 120 }], [8.8, { do: "move", to: [1240, 980], dur: 0.8 }],
    ...PV.tap(12.2, UI.seg(/^Marker$/), { move: 0.9 }), [13.6, { do: "wait", until: said(/PD-L1 in Macrophage/), label: "the marker", max: 120 }], [14.0, { do: "move", to: [1240, 980], dur: 0.8 }],
  ],
});
