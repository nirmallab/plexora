// The corrected map, by sample and by cell type; the genes stay as they are. Narration g02 g03. State U
TOOL = MAP;
PV.story({
  duration: 29.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 29.4, { from: -1 }),
  screenPoses: { MAP: [950, 440, 1.5], PC: [960, 555, 2.0], LIST: [487, 700, 1.7] },
  screenCam: [[0, "MAP"], [11.0, "MAP"], [12.2, "PC"], [21.2, "PC"], [22.6, "LIST"], [29.4, "LIST"]],
  voice: [[0.5, "g02"], [21.1, "g03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MAP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => settled() && imageUp1(), ...colored("imageid"), () => settled() && imageUp1()), label: "the map by sample", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1340, 900], dur: 0.05 }],
    [2.2, { do: "ring", sel: UI.part("isl", 0.195, 0.03, 0.378, 0.212), dur: 5.2, focus: false }],
    ...hit(8.7, UI.side("Color by"), { move: 0.7 }), ...hit(9.55, UI.labels, { move: 0.35, ring: false }), ...hit(10.5, UI.color("cell_type"), { move: 0.5, ring: false }), [10.9, { do: "move", to: [760, 700], dur: 0.8 }],
    [12.5, { do: "ring", sel: UI.part("pc", 0.572, 0.515, 0.778, 0.725), dur: 8.0, focus: false }],
    [23.8, { do: "ring", sel: UI.tool("markers"), dur: 3.4, focus: false }], [25.0, { do: "ring", sel: UI.tool("compare"), dur: 3.4, focus: false }],
  ],
});
