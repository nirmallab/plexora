// As measured, three pairs pass; then the same against chance. Narration g04 g05. State D2
TOOL = COMP;
PV.story({
  duration: 29.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 29.6, { from: -1 }),
  screenPoses: { RES: [950, 340, 1.5], NOTE: [950, 560, 1.5], FORM: [950, 440, 1.55] },
  screenCam: [[0, "RES"], [22.6, "RES"], [23.6, "FORM"], [29.6, "FORM"]],
  voice: [[0.5, "g04"], [12.3, "g05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 900], dur: 0.05 }],
    [0.8, { do: "ring", sel: UI.pcol, dur: 1.8, focus: false }],
    [2.8, { do: "ring", sel: UI.line(COMP, "Epithelial to Macrophage"), dur: 4.4, focus: false }], [3.6, { do: "ring", sel: UI.line(COMP, "Epithelial to T cell"), dur: 3.6, focus: false }], [4.4, { do: "ring", sel: UI.line(COMP, "Epithelial to CD8 T cell"), dur: 2.8, focus: false }],
    [13.4, { do: "ring", sel: UI.line(COMP, "Epithelial to CD8 T cell"), dur: 7.6, focus: false }],
    ...PV.tap(21.6, UI.gear, { move: 0.9 }),
    ...PV.tap(24.4, within(COMP, "button", /^Against chance$/), { move: 0.8 }),
    ...PV.tap(26.6, within(COMP, "button", /^Run as v2$/), { move: 0.8 }),
  ],
});
