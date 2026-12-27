// The map by patient: a small island of three people; patients apart inside plasma cells. Narration g04 g05. State U
TOOL = MAP;
PV.story({
  duration: 19.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 19.6, { from: -1 }),
  screenPoses: { ALL: [950, 470, 1.35], MAP: [900, 470, 1.6], ISL: [600, 290, 2.6], PLA: [1060, 460, 1.9] },
  screenCam: [[0, "MAP"], [2.6, "MAP"], [3.8, "ISL"], [10.8, "ISL"], [12.0, "PLA"], [16.6, "PLA"], [17.6, "MAP"], [19.6, "MAP"]],
  voice: [[0.5, "g04"], [11.5, "g05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MAP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: colored(/cell_type/), label: "the map", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [700, 700], dur: 0.05 }],
    ...hit(1.2, UI.pick("Color by"), { move: 0.6 }), [1.5, { do: "type", text: "patient", cps: 12 }], [2.3, { do: "key", key: "Enter" }], [2.4, { do: "wait", until: colored(/patient/), label: "the patients", max: 240 }], [2.6, { do: "move", to: [1240, 900], dur: 0.7 }],
    [3.8, { do: "ring", sel: UI.part("isl", 0.085, 0.075, 0.16, 0.215), dur: 5.4, focus: false }],
    [12.6, { do: "ring", sel: UI.part("pla", 0.62, 0.28, 0.97, 0.72), dur: 3.4, focus: false }],
  ],
});
