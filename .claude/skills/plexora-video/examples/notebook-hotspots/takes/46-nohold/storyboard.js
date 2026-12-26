// The same run with nothing held in place: the vessels seem to join in. Narration e05 (it runs on into 47-held). State H0
PV.story({
  duration: 13.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 13.0, { from: -1 }),
  screenPoses: { RES: [950, 375, 1.6] },
  screenCam: [[0, "RES"], [13.0, "RES"]],
  voice: [[0.5, "e05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(HOT), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => !!UI.view("Samples")(), pressed(UI.view("Samples")), drawn(), () => true), label: "Samples", max: 120 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1330, 860], dur: 0.05 }],
    [5.0, { do: "ring", sel: UI.line(HOT, "Macrophage + Endothelial"), dur: 7.4, focus: false }],
  ],
});
