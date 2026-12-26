// The trap: double the radius and run again. Narration f01 (it runs on into 52-again). State K1
PV.story({
  duration: 9.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 9.4),
  screenPoses: { TOP: [950, 340, 1.55], FORM: [950, 420, 1.6] },
  screenCam: [[0, "TOP"], [6.0, "TOP"], [6.8, "FORM"], [9.4, "FORM"]],
  voice: [[0.3, "f01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(EDGE), 140)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 800], dur: 0.05 }],
    ...PV.tap(5.0, UI.gear, { move: 0.8 }), [6.2, { do: "wait", until: drive(() => !!UI.row(EDGE, "Edge of")(), () => !!UI.row(EDGE, "Radius")() || press(UI.more()), () => !!UI.row(EDGE, "Radius")(), () => true), label: "the settings", max: 60 }],
    ...PV.tap(6.3, UI.number(EDGE, "Radius"), { move: 0.4 }), [7.1, { do: "call", fn: setField(UI.number(EDGE, "Radius")) }], [7.2, { do: "type", text: "120", cps: 8 }],
    ...PV.tap(7.9, within(EDGE, "button", /^Run as v2$/), { move: 0.7 }),
  ],
});
