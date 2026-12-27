// 592 genes, none passes; the largest crosses zero. Narration h02. State K4
TOOL = COMP;
PV.story({
  duration: 13.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 13.4, { from: -1 }),
  screenPoses: { RES: [950, 420, 1.42], TOP: [950, 330, 1.6] },
  screenCam: [[0, "RES"], [5.0, "RES"], [6.2, "TOP"], [13.4, "TOP"]],
  voice: [[0.5, "h02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [0.8, { do: "ring", sel: UI.pcol, dur: 3.6, focus: false }], [6.4, { do: "ring", sel: UI.line(COMP, "IGHG1"), dur: 5.8, focus: false }],
  ],
});
