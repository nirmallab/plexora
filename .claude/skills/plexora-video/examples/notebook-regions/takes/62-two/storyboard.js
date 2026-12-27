// Two groups: B cells, on four patients. Narration g02. State G2
TOOL = COMP;
PV.story({
  duration: 14.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 14.6, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], TOP: [950, 370, 1.65] },
  screenCam: [[0, "RES"], [0.8, "RES"], [1.8, "TOP"], [7.2, "TOP"], [8.2, "RES"], [14.6, "RES"]],
  voice: [[0.5, "g02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [2.4, { do: "ring", sel: UI.line(COMP, "B cell in Tumor"), dur: 4.8, focus: false }],
    [8.0, { do: "ring", sel: UI.text(COMP, /^B cell in Tumor: .*below 0\.05\.$/s), dur: 5.6, focus: false }],
  ],
});
