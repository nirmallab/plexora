// The zone on the image: hide the cells outside it, then close enough to see cells. Narration f02. State P2
const ready = zoneOn("CRC_04"), page = scrollEl(UI.main, [[0, scrollTo(step(PROX), 110)]]), near = wheelIn(12.7, 2.4, 3.6, 0.35, 0.47);
PV.story({
  duration: 21.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 21.4, { from: -1 }),
  screenPoses: { MAP: [950, 490, 1.5] },
  screenCam: [[0, "MAP"], [21.4, "MAP"]],
  voice: [[0.5, "f02"]],
  tracks(s) { page(s); near(s); },
  cues: [
    sidebar, [0.03, { do: "wait", until: ready, label: "the image", max: 200 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1330, 900], dur: 0.05 }],
    ...PV.tap(3.3, UI.legend("outside"), { move: 0.8 }), [4.6, { do: "move", to: [1330, 900], dur: 0.6 }],
    [5.7, { do: "ring", sel: UI.legend("CD8 T cell"), dur: 1.4, focus: false }], [6.1, { do: "ring", sel: UI.legend("Macrophage"), dur: 1.4, focus: false }], [6.5, { do: "ring", sel: UI.legend("Treg"), dur: 1.4, focus: false }], [9.0, { do: "ring", sel: UI.legend("other type"), dur: 3.0, focus: false }],
  ],
});
