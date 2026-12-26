// Is PD-L1 light as well? The tumor's own level on the curve. Narration e02. State G1, the line opened off film
const ready = show("Against distance", "PD-L1", "Macrophage", /against distance/);
PV.story({
  duration: 12.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 12.6, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.5], NEAR: [790, 412, 2.1] },
  screenCam: [[0, "RES"], [2.2, "RES"], [3.4, "NEAR"], [12.6, "NEAR"]],
  voice: [[0.5, "e02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the line", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    [3.0, { do: "ring", sel: UI.curve("own", "Epithelial itself", 14), dur: 8.6, focus: false }],
  ],
});
