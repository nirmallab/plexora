// The tumor held in place again; what held at other sizes. Narration e06. State H1
PV.story({
  duration: 16.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 16.6, { from: -1 }),
  screenPoses: { RES: [950, 375, 1.6] },
  screenCam: [[0, "RES"], [16.6, "RES"]],
  voice: [[3.6, "e06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(HOT), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => !!UI.view("Samples")(), pressed(UI.view("Samples")), drawn(), () => true), label: "Samples", max: 120 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1330, 860], dur: 0.05 }],
    [0.6, { do: "ring", sel: UI.line(HOT, "Macrophage + Endothelial"), dur: 2.6, focus: false }],
    [6.0, { do: "ring", sel: UI.line(HOT, "CD8 T cell + Macrophage"), dur: 5.0, focus: false }], [11.5, { do: "ring", sel: UI.line(HOT, "Macrophage + Endothelial"), dur: 2.0, focus: false }], [11.6, { do: "ring", sel: UI.line(HOT, "CD8 T cell + Endothelial"), dur: 1.9, focus: false }],
  ],
});
