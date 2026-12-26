// The edge of a tumor nest: every neighbor is outside, so Pan-CK points out at all of them. Narration c05 (it runs on into 26-row). State K0
const ready = drive(() => !!UI.view("Image overlay")(), pressed(UI.view("Image overlay")), () => !!UI.polarMarker(), ...chosen(UI.side("Image"), "CRC_27"), () => /CRC_27/.test(step(POLAR)().innerText),
  ...chosen(UI.polarMarker, "Pan-CK"), () => /Pan-CK vector/.test(step(POLAR)().innerText), ...chosen(UI.polarToward, "CD45"), () => /carrying CD45/.test(step(POLAR)().innerText.replace(/\n/g, " ")),
  ...chosen(vis('button[aria-label^="Cells:"]'), "Epithelial"), pressed(UI.arrows(/^Vectors$/)), pressed(UI.arrows(/^Toward$/)), imageUp(POLAR), () => true);
const page = scrollEl(UI.main, [[0, scrollTo(step(POLAR), 110)]]), near = wheelIn(0.9, 2.6, 5.0, 0.715, 0.103);
PV.story({
  duration: 9.9, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 9.9, { from: -1 }),
  screenPoses: { IMG: [835, 500, 1.75], NEAR: [890, 480, 2.1] },
  screenCam: [[0, "IMG"], [3.2, "IMG"], [4.6, "NEAR"], [9.9, "NEAR"]],
  voice: [[0.5, "c05"]],
  tracks(s) { page(s); near(s); },
  cues: [[0.02, { do: "wait", until: ready, label: "the overlay", max: 300 }], [0.1, { do: "cursor", show: false }]],
});
