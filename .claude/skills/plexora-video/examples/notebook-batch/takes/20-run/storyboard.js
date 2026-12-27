// Add the step: the batch, the method, the cell labels; run. Narration c01 c02 c03. State P
const page = scrollEl(UI.main, [[0, null], [2.3, scrollTo(step(BATCH), 140)]], 0.7);
PV.story({
  duration: 34.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 34.6),
  screenPoses: { LIST: [487, 380, 1.97], FORM: [950, 350, 1.55] },
  screenCam: [[0, "LIST"], [2.0, "LIST"], [3.0, "FORM"], [34.6, "FORM"]],
  voice: [[0.5, "c01"], [12.0, "c02"], [26.7, "c03"]],
  tracks(s) { page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...hit(1.7, UI.tool("batch"), { move: 1.0 }), [2.0, { do: "wait", until: () => !!UI.pick("Batch")(), label: "step added", max: 60 }], [2.4, { do: "move", to: [1180, 700], dur: 0.8 }],
    [3.4, { do: "ring", sel: UI.row(BATCH, "Batch"), dur: 3.0, focus: false }],
    [8.6, { do: "ring", sel: UI.pick("Batch"), dur: 2.8, focus: false }],
    [12.6, { do: "ring", sel: within(BATCH, "button", /^Harmony$/), dur: 8.8, focus: false }], [22.2, { do: "ring", sel: within(BATCH, "button", /^ComBat$/), dur: 2.8, focus: false }], [25.2, { do: "ring", sel: within(BATCH, "button", /^Harmony$/), dur: 1.4, focus: false }],
    ...hit(28.0, UI.pick("Cell labels"), { move: 0.8 }), ...hit(29.5, UI.opt("cell_type · from the file"), { move: 0.6, ring: false }),
    ...hit(33.1, within(BATCH, "button", /^(Run|Correct|Batch correct.*)$/), { move: 0.9 }),
  ],
});
