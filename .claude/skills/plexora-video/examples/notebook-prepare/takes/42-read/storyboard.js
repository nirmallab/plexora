// The map by cell type, by a gene, by the total counts. Narration e02 e03 e04. State U
TOOL = MAP;
const scaled = (name) => () => colored(new RegExp(name))() && [...step(MAP)().querySelectorAll(".sm-emb-scale-name")].some((e) => e.offsetParent && e.textContent.includes(name));
PV.story({
  duration: 33.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 33.0, { from: -1 }),
  screenPoses: { ALL: [950, 470, 1.35], MAP: [900, 470, 1.6], LOW: [820, 560, 1.95] },
  screenCam: [[0, "ALL"], [1.4, "ALL"], [2.6, "MAP"], [21.6, "MAP"], [22.8, "LOW"], [33.0, "LOW"]],
  voice: [[0.5, "e02"], [11.8, "e03"], [19.9, "e04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MAP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: colored(/cell_type/), label: "the map", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 900], dur: 0.05 }],
    [4.0, { do: "ring", sel: UI.part("epi", 0.03, 0.18, 0.33, 0.44), dur: 1.8, focus: false }], [6.0, { do: "ring", sel: UI.part("pla", 0.62, 0.28, 0.97, 0.72), dur: 1.7, focus: false }], [7.8, { do: "ring", sel: UI.part("mac", 0.52, 0.12, 0.75, 0.35), dur: 1.7, focus: false }],
    ...hit(12.2, UI.pick("Color by"), { move: 0.7 }), [12.6, { do: "type", text: "PIGR", cps: 9 }], [13.6, { do: "key", key: "Enter" }], [13.7, { do: "wait", until: scaled("PIGR"), label: "PIGR", max: 240 }], [13.9, { do: "move", to: [1240, 900], dur: 0.7 }],
    [16.9, { do: "ring", sel: UI.part("pig", 0.03, 0.07, 0.33, 0.44), dur: 2.4, focus: false }],
    ...hit(20.0, UI.pick("Color by"), { move: 0.7 }), [20.3, { do: "type", text: "total_counts", cps: 14 }], [21.4, { do: "key", key: "Enter" }], [21.5, { do: "wait", until: scaled("total_counts"), label: "the counts", max: 240 }], [21.8, { do: "move", to: [1240, 900], dur: 0.7 }],
    [23.4, { do: "ring", sel: UI.part("d1", 0.26, 0.45, 0.53, 0.64), dur: 4.4, focus: false }], [23.8, { do: "ring", sel: UI.part("d2", 0.34, 0.71, 0.49, 0.87), dur: 4.0, focus: false }],
  ],
});
