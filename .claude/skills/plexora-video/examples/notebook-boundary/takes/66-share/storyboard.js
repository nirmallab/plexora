// How much of the tumor is edge, by repair status. Narration g05. State K5
TOOL = COMP;
PV.story({
  duration: 17.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 17.2, { from: -1 }),
  screenPoses: { RES: [950, 360, 1.5], TOP: [950, 270, 1.6] },
  screenCam: [[0, "RES"], [8.4, "RES"], [9.6, "TOP"], [17.2, "TOP"]],
  voice: [[0.5, "g05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.text(COMP, /^Difference in how much of each region is at an edge$/), dur: 2.4, focus: false }], [3.8, { do: "ring", sel: UI.text(COMP, /^By MMR/), dur: 2.0, focus: false }],
    [9.6, { do: "ring", sel: UI.line(COMP, "Epithelial, edge facing outside"), dur: 6.4, focus: false }],
  ],
});
