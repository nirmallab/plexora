// Cell types left empty, run again. Narration f01 (it runs on into 52-matrix). State H1
const unpick = (name) => () => { const e = UI.choice(name)(); return !!e && press(e.closest(".sm-ui-opt") || e); };
PV.story({
  duration: 7.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 7.0),
  screenPoses: { TOP: [950, 340, 1.55] },
  screenCam: [[0, "TOP"], [7.0, "TOP"]],
  voice: [[0.5, "f01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(HOT), 140)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => !!UI.gear(), () => press(UI.gear()), () => !!pickIn(HOT, "Cell types")(), () => true), label: "the settings", max: 120 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 640], dur: 0.05 }],
    ...PV.tap(1.6, pickIn(HOT, "Cell types"), { move: 0.7 }), ...PV.tap(2.7, UI.choice("CD8 T cell"), { move: 0.3, ring: false }), ...PV.tap(3.3, UI.choice("Macrophage"), { move: 0.25, ring: false }), ...PV.tap(3.9, UI.choice("Endothelial"), { move: 0.25, ring: false }),
    ...PV.tap(4.6, UI.close, { move: 0.25, ring: false }), ...PV.tap(5.4, within(HOT, "button", /^Run as v2$/), { move: 0.6 }),
  ],
});
