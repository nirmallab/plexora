// The corrected map, by sample and by cell type; the genes stay as they are. Narration g02 g03. State U
TOOL = MAP;
PV.story({
  duration: 24.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 24.2, { from: -1 }),
  screenPoses: { MAP: [950, 440, 1.5], LIST: [487, 700, 1.7] },
  screenCam: [[0, "MAP"], [16.0, "MAP"], [17.4, "LIST"], [24.2, "LIST"]],
  voice: [[0.5, "g02"], [15.9, "g03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MAP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => settled() && imageUp1(), ...colored("imageid"), () => settled() && imageUp1()), label: "the map by sample", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1340, 900], dur: 0.05 }],
    [2.2, { do: "ring", sel: UI.part("isl", 0.735, 0.045, 0.97, 0.27), dur: 4.0, focus: false }],
    ...hit(6.9, UI.side("Color by"), { move: 0.7 }), ...hit(7.75, UI.labels, { move: 0.35, ring: false }), ...hit(8.7, UI.color("cell_type"), { move: 0.5, ring: false }), [9.1, { do: "move", to: [1160, 700], dur: 0.8 }],
    [10.0, { do: "ring", sel: UI.part("pc", 0.08, 0.52, 0.315, 0.745), dur: 5.6, focus: false }],
    [18.6, { do: "ring", sel: UI.tool("markers"), dur: 3.4, focus: false }], [19.8, { do: "ring", sel: UI.tool("compare"), dur: 3.4, focus: false }],
  ],
});
