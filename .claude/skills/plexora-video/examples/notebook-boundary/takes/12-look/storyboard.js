// The patches on the image: do they match what you see? Narration b02 b03. State K0, the image chosen off film
TOOL = AREAS;
const ready = drive(() => !!UI.view("Image overlay")(), pressed(UI.view("Image overlay")), imageUp(AREAS), ...chosen(UI.side("Image"), "CRC_04"), () => /CRC_04/.test(document.body.innerText), pressed(UI.layer(/^Filled$/)), () => true);
const page = scrollEl(UI.main, [[0, scrollTo(step(AREAS), 110)]]), near = wheelIn(6.2, 2.4, 2.2, 0.42, 0.42);
PV.story({
  duration: 17.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 17.0, { from: -1 }),
  screenPoses: { ALL: [950, 480, 1.45], IMG: [830, 440, 1.5] },
  screenCam: [[0, "ALL"], [2.8, "ALL"], [4.0, "IMG"], [17.0, "IMG"]],
  voice: [[0.5, "b02"], [10.9, "b03"]],
  tracks(s) { page(s); near(s); },
  cues: [
    [0.02, { do: "wait", until: ready, label: "the patches", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 900], dur: 0.05 }],
  ],
});
