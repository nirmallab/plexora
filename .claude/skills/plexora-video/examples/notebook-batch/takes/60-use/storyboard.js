// A UMAP takes the corrected values by itself. Narration g01. State B
const page = scrollEl(UI.main, [[0, null], [4.6, scrollTo(step(MAP), 140)]], 0.7);
TOOL = MAP;
PV.story({
  duration: 12.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 12.2),
  screenPoses: { ALL: [560, 420, 1.45], FORM: [950, 350, 1.6] },
  screenCam: [[0, "ALL"], [4.3, "ALL"], [5.3, "FORM"], [12.2, "FORM"]],
  voice: [[0.5, "g01"]],
  tracks(s) { page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    [2.3, { do: "ring", sel: UI.tool("cluster"), dur: 1.4, focus: false }],
    ...hit(4.2, UI.tool("umap"), { move: 0.8 }), [4.5, { do: "wait", until: () => !!UI.pick("Use")(), label: "step added", max: 60 }], ...hit(6.3, UI.number(MAP, "Seed"), { move: 0.6, ring: false }), [6.5, { do: "type", text: "0", cps: 6 }], [6.9, { do: "move", to: [1180, 700], dur: 0.7 }],
    [7.4, { do: "ring", sel: UI.row(MAP, "Use"), dur: 2.4, focus: false }],
    ...hit(10.4, UI.pick("Use"), { move: 0.5 }), ...hit(11.5, UI.opt("Harmony-corrected values"), { move: 0.4, ring: false }),
  ],
});
