// Every cell type at every place: thirty scores, none passes. Narration g02. State K3
TOOL = COMP;
PV.story({
  duration: 15.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 15.8, { from: -1 }),
  screenPoses: { RES: [950, 430, 1.4], P: [960, 380, 1.55], SAID: [950, 780, 1.5] },
  screenCam: [[0, "RES"], [6.4, "RES"], [7.6, "P"], [9.6, "P"], [10.8, "SAID"], [15.8, "SAID"]],
  voice: [[0.5, "g02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [0.7, { do: "ring", sel: UI.names, dur: 2.2, focus: false }], [3.1, { do: "ring", sel: UI.line(COMP, "CD8 T cell, inner edge"), dur: 3.2, focus: false }], [8.2, { do: "ring", sel: UI.pcol, dur: 1.7, focus: false }],
    [11.2, { do: "ring", sel: UI.text(COMP, /^33 patients \(5 dMMR/), dur: 4.2, focus: false }],
  ],
});
