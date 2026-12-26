// Another patient, CRC_04. Narration d03. State N1, the overlay opened off film
const opened = drive(() => press(UI.view("Image\\s*overlay")()), () => imageUp(NICHE)() && !!UI.leg("domain_10")());
const pick = () => { const e = UI.opt("CRC_04")() || UI.item(/^CRC_04$/)(); return e && (e.closest("button, .sm-ui-opt") || e); };
PV.story({
  duration: 15.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 15.0, { from: -1 }),
  screenPoses: { SIDE: [1240, 480, 1.4], IMG: [890, 455, 1.6] },
  screenCam: [[0, "SIDE"], [3.6, "SIDE"], [4.8, "IMG"], [15.0, "IMG"]],
  voice: [[0.5, "d03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NICHE), 110)]]),
  cues: [
    [0.02, { do: "wait", until: opened, label: "the overlay", max: 120 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1525, 760], dur: 0.05 }],
    ...PV.tap(0.8, UI.side("Image"), { move: 0.8 }), ...PV.tap(2.2, pick, { move: 0.7, ring: false }),
    [3.4, { do: "wait", until: () => imageUp(NICHE)() && /CRC_04/.test(UI.side("Image")()?.textContent || ""), label: "the image", max: 90 }],
    [3.5, { do: "move", to: [1525, 900], dur: 0.8 }],
  ],
});
