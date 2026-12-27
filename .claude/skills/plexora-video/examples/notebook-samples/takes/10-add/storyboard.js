// Cell composition: add it, run it. Narration b01. State A
PV.story({
  duration: 11.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 11.6),
  screenPoses: { LIST: [560, 560, 1.7], FORM: [950, 520, 1.5], RES: [950, 520, 1.35] },
  screenCam: [[0, "LIST"], [3.2, "LIST"], [4.1, "FORM"], [9.6, "FORM"], [10.6, "RES"], [11.6, "RES"]],
  voice: [[0.5, "b01"]],
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 760], dur: 0.05 }],
    ...tapAt(2.9, UI.tool("composition"), { move: 0.9 }),
    [3.1, { do: "wait", until: () => !!within(MIX, "button", /^Compute composition$/)(), label: "step added", max: 30 }],
    [4.4, { do: "ring", sel: UI.row(MIX, "Cell labels"), dur: 2.6, focus: false }],
    ...tapAt(8.9, within(MIX, "button", /^Compute composition$/), { move: 0.8 }), [9.1, { do: "move", to: [1340, 900], dur: 0.6 }],
    [9.8, { do: "wait", until: settled, label: "the composition", max: 600 }],
  ],
});
