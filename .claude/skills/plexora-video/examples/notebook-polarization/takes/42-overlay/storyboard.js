// The arrows on the image, close enough to check one. Narration e03 e04. State K0, the pair on the map off film
const ready = drive(() => !!UI.view("Image overlay")(), pressed(UI.view("Image overlay")), () => !!UI.polarMarker(), ...chosen(UI.side("Image"), "CRC_35"), () => /in CRC_35|CRC_35 \(/.test(step(POLAR)().innerText.replace(/\n/g, " ")),
  ...chosen(UI.polarMarker, "PD-1"), () => /PD-1 vector/.test(step(POLAR)().innerText), ...chosen(UI.polarToward, "PD-L1"), () => /carrying PD-L1/.test(step(POLAR)().innerText.replace(/\n/g, " ")),
  pressed(UI.arrows(/^Vectors$/)), pressed(UI.arrows(/^Toward$/)), imageUp(POLAR), pressed(UI.arrows(/^Tissue map$/)), () => true);
const page = scrollEl(UI.main, [[0, scrollTo(step(POLAR), 110)]]), near = wheelIn(3.8, 3.4, 10.4, 0.19, 0.499);
PV.story({
  duration: 22.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 22.4, { from: -1 }),
  screenPoses: { ALL: [900, 420, 1.45], IMG: [835, 520, 1.75], CELL: [640, 520, 3.0] },
  screenCam: [[0, "ALL"], [2.6, "ALL"], [3.8, "IMG"], [7.0, "IMG"], [8.4, "CELL"], [10.2, "CELL"], [11.4, "IMG"], [15.6, "IMG"], [16.9, "CELL"], [22.4, "CELL"]],
  voice: [[0.5, "e03"], [16.0, "e04"]],
  tracks(s) { page(s); near(s); },
  cues: [
    [0.02, { do: "wait", until: ready, label: "the map", max: 120 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 900], dur: 0.05 }],
    ...PV.tap(0.4, UI.arrows(/^Image overlay$/), { move: 0.8 }), [2.0, { do: "wait", until: imageUp(POLAR), label: "the image", max: 90 }], [2.2, { do: "move", to: [1240, 900], dur: 0.7 }],
    ...PV.tap(12.6, vis(".sm-emb-layer", /^Outlines$/), { move: 0.9 }), [14.4, { do: "move", to: [1240, 900], dur: 0.8 }],
  ],
});
