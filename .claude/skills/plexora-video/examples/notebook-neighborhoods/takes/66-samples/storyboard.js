// Samples: the B cell area, a dot a patient, the brackets. Narration g05 g06. State N5, Samples opened off film
TOOL = COMP;
const opened = drive(() => !!UI.view("Samples")(), () => press(UI.view("Samples")()), drawn(/Share of B cell area in each patient/));
PV.story({
  duration: 25.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 25.0, { from: -1 }),
  screenPoses: { SIDE: [1178, 430, 1.3], DOT: [945, 390, 1.65], ZERO: [955, 440, 1.7] },
  screenCam: [[0, "SIDE"], [0.9, "SIDE"], [2.1, "DOT"], [17.4, "DOT"], [18.8, "ZERO"], [25.0, "ZERO"]],
  voice: [[0.5, "g05"], [13.7, "g06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: opened, label: "Samples", max: 60 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1525, 940], dur: 0.05 }],
    [4.5, { do: "ring", sel: UI.data("rec", 1.72, 2.28, -0.0035, 0.016), dur: 2.6, focus: false }],
    [7.3, { do: "ring", sel: UI.zone("br", 0.1, 0.02, 0.92, 0.24), dur: 3.2, focus: false }],
    [10.8, { do: "ring", sel: UI.data("g0", -0.28, 0.28, -0.0035, 0.054), dur: 2.4, focus: false }], [10.8, { do: "ring", sel: UI.data("g1", 0.72, 1.28, -0.0035, 0.07), dur: 2.4, focus: false }],
    [20.2, { do: "ring", sel: UI.data("zero", 1.72, 2.28, -0.0035, 0.004), dur: 4.4, focus: false }],
  ],
});
