// Leaving out the closest cells: the setting. Narration e03. State G1, the settings opened off film
const ready = drive(() => !!UI.gear(), pressed(UI.gear), () => !!UI.more(), () => press(UI.more()), () => !!UI.row(GRAD, "Nearest distance")(), () => true);
const nearest = UI.number(GRAD, "Nearest distance");
PV.story({
  duration: 12.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 12.8, { from: -1 }),
  screenPoses: { MORE: [950, 470, 1.6] },
  screenCam: [[0, "MORE"], [12.8, "MORE"]],
  voice: [[0.5, "e03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the settings", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    [0.8, { do: "ring", sel: UI.row(GRAD, "Nearest distance"), dur: 2.0, focus: false }],
    ...PV.tap(2.6, nearest, { move: 0.8 }), [3.9, { do: "call", fn: setField(nearest) }], [4.1, { do: "type", text: "30", cps: 5 }], [4.8, { do: "call", fn: () => { document.activeElement.blur(); } }], [5.0, { do: "move", to: [1240, 940], dur: 0.8 }],
  ],
});
