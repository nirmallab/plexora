// Add UMAP: color by, seed, run. Narration e01. State P
TOOL = MAP;
const done = () => colored(/cell_type/)() && !!within(MAP, "button", /^Rerun$/)();
const page = scrollEl(UI.main, [[0, null], [2.7, scrollTo(step(MAP), 140)], [15.6, scrollTo(step(MAP), 110)]], [0.8, 0.03]);
PV.story({
  duration: 17.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 17.4),
  screenPoses: { LIST: [487, 520, 1.97], FORM: [950, 360, 1.55], RES: [950, 470, 1.35] },
  screenCam: [[0, "LIST"], [2.3, "LIST"], [3.3, "FORM"], [15.55, "FORM"], [15.65, "RES"], [17.4, "RES"]],
  voice: [[0.5, "e01"]],
  tracks(s) { page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...hit(2.0, UI.tool("umap"), { move: 0.9 }), [2.5, { do: "wait", until: () => !!UI.row(MAP, "Color by")(), label: "step added", max: 30 }], [2.8, { do: "move", to: [1190, 640], dur: 0.8 }],
    ...hit(6.6, UI.pick("Color by"), { move: 0.8 }), ...hit(7.9, vis(".sm-ui-opt", /^cell_type/), { move: 0.6, ring: false }),
    ...hit(9.8, UI.number(MAP, "Seed"), { move: 0.7 }), [10.2, { do: "type", text: "0", cps: 6 }],
    ...hit(14.9, within(MAP, "button", /^Generate UMAP$/), { move: 0.9 }), [15.5, { do: "wait", until: done, label: "the map", max: 1500 }], [15.8, { do: "move", to: [1520, 960], dur: 0.8 }],
  ],
});
