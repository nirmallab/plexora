// The edge on the image, then who the cells are. Narration e01 e02. State K1, the image chosen off film
const ready = drive(() => !!UI.view("Image overlay")(), pressed(UI.view("Image overlay")), imageUp(EDGE), ...chosen(UI.side("Image"), "CRC_04"), pressed(UI.layer(/^Filled$/)), () => true);
const page = scrollEl(UI.main, [[0, scrollTo(step(EDGE), 110)]]), near = wheelIn(8.4, 2.4, 2.6, 0.42, 0.42);
const row = (name) => () => { const e = [...step(EDGE)().querySelectorAll(".sm-emb-legend-row")].find((r) => r.offsetParent && r.textContent.trim().startsWith(name)), r = e.getBoundingClientRect(); return [r.left + 60, r.top + r.height / 2]; };
PV.story({
  duration: 22.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 22.0),
  screenPoses: { ALL: [950, 480, 1.45], IMG: [830, 440, 1.5] },
  screenCam: [[0, "ALL"], [7.4, "ALL"], [8.6, "IMG"], [22.0, "IMG"]],
  voice: [[0.5, "e01"], [12.6, "e02"]],
  tracks(s) { page(s); near(s); },
  cues: [
    [0.02, { do: "wait", until: ready, label: "the edge", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 900], dur: 0.05 }],
    [5.3, { do: "ring", sel: UI.item(/^inner edge/), dur: 1.5, focus: false }], [7.0, { do: "ring", sel: UI.item(/^outer edge/), dur: 1.4, focus: false }],
    ...PV.tap(12.8, UI.seg(/^Cell types$/), { move: 0.8 }), [14.3, { do: "wait", until: () => /CD8 T cell/.test(step(EDGE)().innerText), label: "the cell types", max: 60 }], [14.5, { do: "move", to: row("Immune"), dur: 0.6 }], [15.2, { do: "down" }], [15.3, { do: "move", to: row("Unknown"), dur: 0.9 }], [16.3, { do: "up" }], [16.5, { do: "move", to: [1240, 900], dur: 0.6 }],   // a drag over the rows hides them
    [17.0, { do: "ring", sel: UI.item(/^CD8 T cell/), dur: 2.0, focus: false }],
  ],
});
