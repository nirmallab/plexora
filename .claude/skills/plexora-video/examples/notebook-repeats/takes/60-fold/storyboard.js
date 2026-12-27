// Fold change: one image against the other of the same patient. Narration h01. State M
TOOL = FOLD;
const found = () => !UI.choice("CRC_01")() && !!UI.choice("CRC_35")();
const list = toEnd(0.1), page = scrollEl(UI.main, [[0, null], [6.6, scrollTo(step(FOLD), 140)]], 0.6);
PV.story({
  duration: 18.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 18.4),
  screenPoses: { LIST: [487, 760, 1.97], LIB: [960, 540, 1.12], CARD: [1040, 790, 1.7], FORM: [950, 340, 1.55] },
  screenCam: [[0, "LIST"], [4.0, "LIST"], [4.7, "LIB"], [6.5, "LIB"], [7.3, "FORM"], [18.4, "FORM"]],
  voice: [[0.5, "h01"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(3.4, advanced, { move: 0.8 }), [4.7, { do: "wait", until: lib, label: "the cards", max: 60 }],
    ...PV.tap(5.4, add(FOLD), { move: 0.7 }), [6.5, { do: "wait", until: () => !!pickIn(FOLD, "From")(), label: "step added", max: 60 }],
    ...PV.tap(7.6, pickIn(FOLD, "From"), { move: 0.4 }), opened(8.4, UI.choice("CRC_01")), [8.6, { do: "type", text: "35", cps: 5 }], [9.35, { do: "wait", until: found, label: "the search", max: 30 }],
    ...PV.tap(9.4, UI.choice("CRC_35"), { move: 0.4, ring: false }), ...PV.tap(10.3, UI.close, { move: 0.35, ring: false }),
    ...PV.tap(11.1, pickIn(FOLD, "To"), { move: 0.4 }), opened(11.85, UI.choice("CRC_01")), [12.0, { do: "type", text: "35", cps: 5 }], [12.65, { do: "wait", until: found, label: "the search", max: 30 }],
    ...PV.tap(12.7, UI.choice("CRC_35b"), { move: 0.35, ring: false }), ...PV.tap(13.6, UI.close, { move: 0.35, ring: false }),
    [14.6, { do: "ring", sel: UI.row(FOLD, "From"), dur: 1.3, focus: false }], [14.6, { do: "ring", sel: UI.row(FOLD, "To"), dur: 1.3, focus: false }],
    ...PV.tap(16.0, within(FOLD, "button", /^Compute fold change$/), { move: 0.6 }),
  ],
});
