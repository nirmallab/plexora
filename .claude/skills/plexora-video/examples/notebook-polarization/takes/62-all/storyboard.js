// Every pair at once: more than four hundred, none of which passes. Narration g02. State K3
TOOL = COMP;
PV.story({
  duration: 12.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 12.2, { from: -1 }),
  screenPoses: { RES: [950, 410, 1.45], P: [960, 380, 1.6] },
  screenCam: [[0, "RES"], [4.0, "RES"], [5.2, "P"], [12.2, "P"]],
  voice: [[0.5, "g02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.names, dur: 2.6, focus: false }], [4.2, { do: "ring", sel: UI.line(COMP, "CD8a toward CD45 in Macrophage"), dur: 2.0, focus: false }], [5.8, { do: "ring", sel: UI.pcol, dur: 5.4, focus: false }],
  ],
});
