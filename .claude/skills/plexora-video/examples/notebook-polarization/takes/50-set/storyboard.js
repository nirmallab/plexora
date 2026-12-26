// Toward: Cell types, run again. Narration f01 (it runs on into 52-types). State K0
PV.story({
  duration: 7.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 7.2),
  screenPoses: { TOP: [950, 340, 1.55], FORM: [950, 440, 1.6] },
  screenCam: [[0, "TOP"], [3.0, "TOP"], [4.0, "FORM"], [7.2, "FORM"]],
  voice: [[0.5, "f01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(POLAR), 140)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(POLAR)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 640], dur: 0.05 }],
    ...PV.tap(1.6, UI.gear, { move: 0.8 }), [2.8, { do: "wait", until: drive(() => !!UI.row(POLAR, "Markers")(), () => !!UI.row(POLAR, "Toward")() || press(UI.more()), () => !!UI.row(POLAR, "Toward")(), () => true), label: "the settings", max: 60 }],
    ...PV.tap(3.6, within(POLAR, "button", /^Cell types$/), { move: 0.7 }), [4.8, { do: "ring", sel: UI.row(POLAR, "Toward"), dur: 1.8, focus: false }],
    ...PV.tap(5.5, within(POLAR, "button", /^Run as v2$/), { move: 0.8 }),
  ],
});
