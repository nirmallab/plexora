// Left against right: no sign of a difference. Narration g04. State G3
TOOL = COMP;
const ready = drive(() => !!UI.view("Samples")(), pressed(UI.view("Samples")), drawn(/PD-L1 in Macrophage in each patient/), () => true);
PV.story({
  duration: 11.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 11.0, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.5] },
  screenCam: [[0, "RES"], [11.0, "RES"]],
  voice: [[0.5, "g04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    [5.4, { do: "ring", sel: UI.said(/0\.5/), dur: 4.6, focus: false }],
  ],
});
