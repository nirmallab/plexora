// 510 markers, none passes; the largest is OLFM4. Narration i02. State G2
TOOL = COMP;
PV.story({
  duration: 9.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(8, 9.0, { from: -1 }),
  screenPoses: { RES: [950, 420, 1.42], TOP: [950, 330, 1.6] },
  screenCam: [[0, "RES"], [3.6, "RES"], [4.6, "TOP"], [9.0, "TOP"]],
  voice: [[0.5, "i02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [0.8, { do: "ring", sel: UI.pcol, dur: 3.0, focus: false }], [4.8, { do: "ring", sel: UI.line(COMP, "OLFM4"), dur: 3.8, focus: false }],
  ],
});
