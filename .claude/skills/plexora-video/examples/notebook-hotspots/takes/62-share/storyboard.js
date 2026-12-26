// How much is hot, right against left: it passes, and it follows how many vessels there are. Narration g02. State C1
TOOL = COMP;
PV.story({
  duration: 17.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 17.4, { from: -1 }),
  screenPoses: { RES: [950, 380, 1.5], TOP: [950, 350, 1.65] },
  screenCam: [[0, "RES"], [2.2, "RES"], [3.4, "TOP"], [17.4, "TOP"]],
  voice: [[0.5, "g02"]],
  captions: [[11.6, 16.9, "Endothelial cells: 1.8% on the right, 3.4% on the left"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [5.8, { do: "ring", sel: UI.line(COMP, "Endothelial: hot"), dur: 5.0, focus: false }],
  ],
});
