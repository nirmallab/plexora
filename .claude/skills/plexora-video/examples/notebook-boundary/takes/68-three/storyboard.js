// Three groups: a column each, one p a row, gray where a group is too small. Narration g06. State K6
TOOL = COMP;
PV.story({
  duration: 12.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 12.2, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.35], LOW: [950, 660, 1.35] },
  screenCam: [[0, "RES"], [6.9, "RES"], [8.1, "LOW"], [12.2, "LOW"]],
  voice: [[0.5, "g06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [2.6, { do: "ring", sel: UI.zone("cols", 0, -0.05, 1, 1), dur: 1.6, focus: false }], [5.3, { do: "ring", sel: UI.pcol, dur: 1.5, focus: false }], [8.1, { do: "ring", sel: UI.block(COMP, "gray", "Endothelial, inner edge", "pMMR, no recurrence", "T cell, inside", "pMMR, recurred"), dur: 3.5, focus: false }],
  ],
});
