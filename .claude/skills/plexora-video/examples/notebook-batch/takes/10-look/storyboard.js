// What the counts were normalized to, then the map by cell type, two islands of one type, then by sample. Narration b01 b02 b03. State P
TOOL = MAP;
PV.story({
  duration: 43.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 43.8),
  screenPoses: { ALL: [960, 540, 1.0], NORM: [950, 340, 1.6], MAP: [950, 440, 1.5], ISL: [700, 355, 2.1], TOP: [760, 380, 1.8] },
  screenCam: [[0, "ALL"], [6.8, "ALL"], [8.0, "NORM"], [11.6, "NORM"], [12.9, "MAP"], [20.5, "MAP"], [21.9, "ISL"], [28.5, "ISL"], [29.3, "TOP"], [31.9, "TOP"], [33.0, "ISL"], [38.9, "ISL"], [40.3, "MAP"], [43.8, "MAP"]],
  voice: [[0.5, "b01"], [20.3, "b02"], [28.9, "b03"]],
  tracks: scrollEl(UI.main, [[0, 0], [11.7, scrollTo(step(MAP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => settled() && imageUp1(), label: "the map", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1340, 900], dur: 0.05 }],
    [2.4, { do: "ring", sel: UI.item(/^9 images/), dur: 4.6, focus: false }],
    [8.1, { do: "ring", sel: UI.item(/^200 counts per cell/), dur: 3.2, focus: false }], [17.7, { do: "ring", sel: UI.side("Color by"), dur: 2.2, focus: false }],
    [20.6, { do: "ring", sel: UI.part("small", 0.09, 0.08, 0.152, 0.205), dur: 7.4, focus: false }], [20.8, { do: "ring", sel: UI.part("big", 0.034, 0.187, 0.292, 0.437), dur: 7.2, focus: false }],
    ...hit(29.0, UI.side("Color by"), { move: 0.7 }), ...hit(30.0, UI.meta, { move: 0.4, ring: false }), ...hit(31.1, UI.color("imageid"), { move: 0.5, ring: false }), [31.6, { do: "move", to: [1340, 860], dur: 0.8 }],
    [33.1, { do: "ring", sel: UI.part("small", 0.09, 0.08, 0.152, 0.205), dur: 6.0, focus: false }],
  ],
});
