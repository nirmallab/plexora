// Mixed model: where it is, Compare, Patient, run. Narration f01. State C2
const list = toEnd(0.1), page = scrollEl(UI.main, [[0, null], [3.7, scrollTo(step(MIX), 140)]], 0.6);
TOOL = MIX;
PV.story({
  duration: 12.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 12.6),
  screenPoses: { LIST: [487, 760, 1.97], LIB: [960, 540, 1.12], CARD: [760, 790, 1.7], FORM: [950, 340, 1.55] },
  screenCam: [[0, "LIST"], [1.5, "LIST"], [2.1, "LIB"], [3.7, "LIB"], [4.4, "FORM"], [12.6, "FORM"]],
  voice: [[0.5, "f01"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(0.8, advanced, { move: 0.6 }), [2.0, { do: "wait", until: lib, label: "the cards", max: 60 }],
    ...PV.tap(2.6, add(MIX), { move: 0.7 }), [3.65, { do: "wait", until: () => !!UI.pick("Patient")(), label: "step added", max: 60 }],
    ...PV.tap(4.4, UI.pick("Compare"), { move: 0.4 }), opened(5.15, UI.opt("MMR")), ...PV.tap(5.2, UI.opt("MMR"), { move: 0.35, ring: false }),
    ...PV.tap(6.3, UI.pick("Patient"), { move: 0.5 }), opened(7.3, UI.opt("patient")), ...PV.tap(7.4, UI.opt("patient"), { move: 0.4, ring: false }),
    [8.4, { do: "ring", sel: UI.row(MIX, "Patient"), dur: 1.5, focus: false }],
    ...PV.tap(10.5, within(MIX, "button", /^Fit mixed model$/), { move: 0.6 }),
  ],
});
