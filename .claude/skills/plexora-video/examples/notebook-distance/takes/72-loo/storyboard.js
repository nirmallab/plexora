// Leave one out: a bar that crosses the middle. Narration h01. State D2
TOOL = COMP;
PV.story({
  duration: 22.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 22.8),
  screenPoses: { SIDE: [1130, 420, 1.3], RES: [950, 380, 1.5] },
  screenCam: [[0, "SIDE"], [6.9, "SIDE"], [8.1, "RES"], [22.8, "RES"]],
  voice: [[0.5, "h01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    sidebar_("Leave one\\s*out"), [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 860], dur: 0.05 }],
    ...PV.tap(4.4, UI.view("Leave one\\s*out"), { move: 0.9 }),
    [6.2, { do: "wait", until: drawn(/Without (any )?one patient/), label: "Leave one out", max: 120 }],
    [6.4, { do: "move", to: [1520, 900], dur: 0.9 }],
    [9.2, { do: "ring", sel: UI.line(COMP, "CD4 T cell to Epithelial"), dur: 3.4, focus: false }],
    [13.2, { do: "ring", sel: UI.line(COMP, "Epithelial to Macrophage"), dur: 3.6, focus: false }], [13.4, { do: "ring", sel: UI.line(COMP, "Epithelial to T cell"), dur: 3.4, focus: false }], [13.6, { do: "ring", sel: UI.line(COMP, "Epithelial to CD8 T cell"), dur: 3.2, focus: false }],
  ],
});
