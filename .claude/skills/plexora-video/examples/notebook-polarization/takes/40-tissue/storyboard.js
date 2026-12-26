// A square of By image to the tissue: arrows, Strength, Heatmap. Narration e01 e02. State K0
const ready = drive(() => !!UI.view("By image")(), pressed(UI.view("By image")), drawn(/in each image/), ...chosen(UI.side("Marker"), "PD-1"), drawn(/PD-1 pointing/), () => true);
const page = scrollEl(UI.main, [[0, scrollTo(step(POLAR), 110)]]), near = wheelIn(3.4, 2.2, 3.4, 0.2, 0.55), more = wheelIn(19.0, 1.6, 2.2, 0.32, 0.42);
PV.story({
  duration: 22.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 22.0),
  screenPoses: { GRID: [940, 430, 1.55], MAP: [870, 420, 1.6] },
  screenCam: [[0, "GRID"], [2.6, "GRID"], [2.7, "MAP"], [22.0, "MAP"]],
  voice: [[0.5, "e01"], [13.2, "e02"]],
  tracks(s) { page(s); near(s); more(s); },
  cues: [
    [0.02, { do: "wait", until: ready, label: "By image", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 760], dur: 0.05 }],
    [0.2, { do: "move", to: UI.square(POLAR, "PD-L1", "CRC_35"), dur: 0.8 }], [1.1, { do: "click" }], ...PV.tap(1.5, UI.menu(/^See in tissue$/), { move: 0.5, ring: false }),
    [2.5, { do: "wait", until: drive(() => /CRC_35/.test(step(POLAR)().innerText) && !!UI.arrows(/^Tissue map$/)(), pressed(UI.arrows(/^Tissue map$/)), pressed(UI.arrows(/^Vectors$/)), pressed(UI.arrows(/^Toward$/)), () => /cells carry a PD-1 vector/.test(step(POLAR)().innerText), () => true), label: "the map", max: 300 }],
    [2.7, { do: "move", to: [1240, 900], dur: 0.6 }],
    ...PV.tap(13.0, UI.arrows(/^Strength$/), { move: 0.9 }), ...PV.tap(17.4, UI.arrows(/^Heatmap$/), { move: 0.7 }), [19.4, { do: "move", to: [1240, 900], dur: 0.7 }],
  ],
});
