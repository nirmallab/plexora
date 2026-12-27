// Nine people; add the tool, count each patient, run. Narration b01 b02. State C
const done = () => bars() && !!within(GENES, "button", /^Rerun$/)();
const page = scrollEl(UI.main, [[0, null], [12.8, scrollTo(step(GENES), 140)], [25.9, scrollTo(step(GENES), 110)]], [0.8, 0.03]);
PV.story({
  duration: 28.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 28.0),
  screenPoses: { ALL: [960, 540, 1.0], TOP: [560, 330, 1.7], LIST: [487, 560, 1.97], FORM: [950, 340, 1.6], RES: [950, 400, 1.45] },
  screenCam: [[0, "ALL"], [0.8, "ALL"], [2.0, "TOP"], [8.6, "TOP"], [9.8, "LIST"], [12.2, "LIST"], [13.2, "FORM"], [25.9, "FORM"], [26.0, "RES"], [28.0, "RES"]],
  voice: [[0.5, "b01"], [13.4, "b02"]],
  tracks(s) { page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    [2.2, { do: "ring", sel: UI.item(/^9 images/), dur: 3.0, focus: false }], [8.6, { do: "ring", sel: () => step("Clustering")(), dur: 1.4, focus: false }],
    ...hit(11.3, UI.tool("markers"), { move: 1.0 }),
    [12.7, { do: "wait", until: () => !!UI.row(GENES, "Groups")(), label: "step added", max: 30 }], [13.0, { do: "move", to: [1190, 640], dur: 0.8 }],
    [13.8, { do: "ring", sel: UI.row(GENES, "Groups"), dur: 1.5, focus: false }],
    ...hit(15.9, UI.more, { move: 0.8 }), ...hit(18.0, UI.pick("Count each"), { move: 0.7 }), ...hit(19.3, UI.opt("patient"), { move: 0.5, ring: false }),
    [20.4, { do: "ring", sel: UI.row(GENES, "Count each"), dur: 3.4, focus: false }],
    ...hit(24.8, within(GENES, "button", /^Find markers$/), { move: 0.9 }),
    [25.9, { do: "wait", until: done, label: "the markers", max: 400 }],
  ],
});
