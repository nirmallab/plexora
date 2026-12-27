// The patches on the image: hide the cells in none, then close enough to see cells. Narration d02. State P2
const ready = patchesOn("CRC_37"), page = scrollEl(UI.main, [[0, scrollTo(step(AGG), 110)]]), near = wheelIn(8.6, 2.2, 2.6, 0.5, 0.72);
PV.story({
  duration: 16.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 16.2, { from: -1 }),
  screenPoses: { MAP: [950, 490, 1.5] },
  screenCam: [[0, "MAP"], [16.2, "MAP"]],
  voice: [[0.5, "d02"]],
  tracks(s) { page(s); near(s); },
  cues: [
    sidebar, [0.03, { do: "wait", until: ready, label: "the image", max: 200 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1330, 900], dur: 0.05 }],
    ...PV.tap(3.7, UI.legend("In no patch"), { move: 0.8 }), [5.0, { do: "move", to: [1330, 900], dur: 0.6 }],
    [6.0, { do: "ring", sel: UI.legend("Lymphocyte"), dur: 2.4, focus: false }],
  ],
});
