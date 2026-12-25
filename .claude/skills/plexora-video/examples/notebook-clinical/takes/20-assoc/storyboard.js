// Yes or no: Association with outcome, on cell types, Recurred, each patient once, yes. Narration c01 c02. State O
PV.story({
  duration: 21.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 21.0),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 390, 1.48] },
  screenCam: [[0, "LIST"], [3.6, "LIST"], [4.8, "FORM"], [21.0, "FORM"]],
  voice: [[0.5, "c01"], [11.0, "c02"]],
  tracks: scrollEl(UI.main, [[0, null], [4.0, scrollTo(step(ASSOC), 140)]], 1.0),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(1.8, UI.tool("association"), { move: 1.1 }),
    [3.8, { do: "wait", until: () => !!within(ASSOC, "button", /^Test association$/)(), label: "step added", max: 30 }],
    [4.6, { do: "ring", sel: UI.row(ASSOC, "What"), dur: 3.4, focus: false }],
    ...PV.tap(8.2, UI.pick("Outcome"), { move: 0.8 }), ...PV.tap(9.8, UI.opt("Recurred"), { move: 0.6, ring: false }),
    ...PV.tap(11.0, UI.pick("Count each"), { move: 0.7 }), ...PV.tap(12.4, UI.opt("patient"), { move: 0.6, ring: false }),
    ...PV.tap(13.6, UI.more, { move: 0.7 }), ...PV.tap(15.0, UI.number(ASSOC, "Responding group"), { move: 0.6 }),
    [16.4, { do: "type", text: "yes", cps: 9 }],
    ...PV.tap(17.6, within(ASSOC, "button", /^Test association$/), { move: 1.0 }),
  ],
});
