// The map by cell type, two islands of one type, then by sample. Narration b01 b02 b03. State P
TOOL = MAP;
PV.story({
  duration: 38.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 38.8),
  screenPoses: { ALL: [960, 540, 1.0], MAP: [950, 440, 1.5], ISL: [820, 330, 2.3], TOP: [860, 380, 1.75] },
  screenCam: [[0, "ALL"], [7.6, "ALL"], [9.2, "MAP"], [15.6, "MAP"], [17.0, "ISL"], [23.6, "ISL"], [24.4, "TOP"], [27.0, "TOP"], [28.1, "ISL"], [34.0, "ISL"], [35.4, "MAP"], [38.8, "MAP"]],
  voice: [[0.5, "b01"], [15.4, "b02"], [24.0, "b03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MAP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => settled() && imageUp1(), label: "the map", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1340, 900], dur: 0.05 }],
    [2.4, { do: "ring", sel: UI.item(/^9 images/), dur: 4.6, focus: false }],
    [12.8, { do: "ring", sel: UI.side("Color by"), dur: 2.2, focus: false }],
    [15.7, { do: "ring", sel: UI.part("small", 0.345, 0.03, 0.41, 0.125), dur: 7.4, focus: false }], [15.9, { do: "ring", sel: UI.part("big", 0.215, 0.12, 0.38, 0.36), dur: 7.2, focus: false }],
    ...hit(24.1, UI.side("Color by"), { move: 0.7 }), ...hit(25.1, UI.meta, { move: 0.4, ring: false }), ...hit(26.2, UI.color("imageid"), { move: 0.5, ring: false }), [26.7, { do: "move", to: [1160, 420], dur: 0.8 }],
    [28.2, { do: "ring", sel: UI.part("small", 0.345, 0.03, 0.41, 0.125), dur: 6.0, focus: false }],
  ],
});
