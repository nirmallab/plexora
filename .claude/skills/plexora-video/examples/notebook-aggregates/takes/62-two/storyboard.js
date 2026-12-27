// The share against chance, two groups. Narration g02. State P4
TOOL = COMP;
PV.story({
  duration: 11.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 11.4, { from: -1 }),
  screenPoses: { RES: [950, 390, 1.5] },
  screenCam: [[0, "RES"], [11.4, "RES"]],
  voice: [[0.5, "g02"]],
  captions: [[0.8, 5.4, "dMMR: repair is broken · pMMR: repair works"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [3.5, { do: "ring", sel: UI.line(COMP, "Lymphocyte"), dur: 2.0, focus: false }], [5.6, { do: "ring", sel: UI.pcol, dur: 3.0, focus: false }],
  ],
});
