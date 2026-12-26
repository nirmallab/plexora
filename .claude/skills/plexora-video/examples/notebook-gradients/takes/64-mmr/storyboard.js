// Five patients against twenty-eight: steeper, and it does not pass. Narration g03. State G2
TOOL = COMP;
const ready = drive(() => !!UI.view("Samples")(), pressed(UI.view("Samples")), drawn(/PD-L1 in Macrophage in each patient/), () => true);
PV.story({
  duration: 15.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 15.4, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.5] },
  screenCam: [[0, "RES"], [15.4, "RES"]],
  voice: [[0.5, "g03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    [3.0, { do: "ring", sel: UI.data("d", 0.75, 1.25, -0.62, 0.16), dur: 5.0, focus: false }], [9.8, { do: "ring", sel: UI.said(/0\.08/), dur: 4.4, focus: false }],
  ],
});
