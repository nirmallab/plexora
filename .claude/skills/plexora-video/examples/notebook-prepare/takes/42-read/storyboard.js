// The map by cell type, by a gene, by the total counts. Narration e02 e03 e04. State U
TOOL = MAP;
const scaled = (name) => () => colored(new RegExp(name))() && [...step(MAP)().querySelectorAll(".sm-emb-scale-name")].some((e) => e.offsetParent && e.textContent.includes(name));
PV.story({
  duration: 30.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 30.4, { from: -1 }),
  screenPoses: { ALL: [950, 470, 1.35], MAP: [900, 470, 1.6], LOW: [820, 560, 1.95] },
  screenCam: [[0, "ALL"], [1.4, "ALL"], [2.6, "MAP"], [19.2, "MAP"], [20.4, "LOW"], [30.4, "LOW"]],
  voice: [[0.5, "e02"], [9.4, "e03"], [17.5, "e04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MAP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: colored(/cell_type/), label: "the map", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 900], dur: 0.05 }],
    [4.0, { do: "ring", sel: UI.part("epi", 0.03, 0.18, 0.33, 0.44), dur: 1.7, focus: false }], [5.8, { do: "ring", sel: UI.part("pla", 0.62, 0.28, 0.97, 0.72), dur: 1.5, focus: false }], [7.4, { do: "ring", sel: UI.part("mac", 0.52, 0.12, 0.75, 0.35), dur: 1.7, focus: false }],
    ...hit(9.8, UI.pick("Color by"), { move: 0.7 }), [10.2, { do: "type", text: "PIGR", cps: 9 }], [11.2, { do: "key", key: "Enter" }], [11.3, { do: "wait", until: scaled("PIGR"), label: "PIGR", max: 240 }], [11.5, { do: "move", to: [1240, 900], dur: 0.7 }],
    [14.5, { do: "ring", sel: UI.part("pig", 0.03, 0.07, 0.33, 0.44), dur: 2.4, focus: false }],
    ...hit(17.6, UI.pick("Color by"), { move: 0.7 }), [17.9, { do: "type", text: "total_counts", cps: 14 }], [19.0, { do: "key", key: "Enter" }], [19.1, { do: "wait", until: scaled("total_counts"), label: "the counts", max: 240 }], [19.4, { do: "move", to: [1240, 900], dur: 0.7 }],
    [21.0, { do: "ring", sel: UI.part("d1", 0.26, 0.45, 0.53, 0.64), dur: 4.4, focus: false }], [21.4, { do: "ring", sel: UI.part("d2", 0.34, 0.71, 0.49, 0.87), dur: 4.0, focus: false }],
  ],
});
