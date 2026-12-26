// Three groups: one p for all, then two at a time. Narration g05. State G4
TOOL = COMP;
const ready = drive(() => !!UI.view("Samples")(), pressed(UI.view("Samples")), drawn(/PD-L1 in Macrophage in each patient/), () => true);
PV.story({
  duration: 15.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 15.6, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.5], SIDE: [1130, 420, 1.3], PAIRS: [930, 330, 1.7] },
  screenCam: [[0, "RES"], [5.4, "RES"], [6.4, "SIDE"], [8.4, "SIDE"], [9.5, "PAIRS"], [15.6, "PAIRS"]],
  voice: [[0.5, "g05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    [2.6, { do: "ring", sel: UI.said(/All 3 groups/), dur: 3.0, focus: false }],
    ...PV.tap(6.4, UI.view("Pairs of\\s*groups"), { move: 0.8 }), [7.8, { do: "wait", until: drawn(/recurred vs/), label: "the pairs", max: 90 }], [8.0, { do: "move", to: [1240, 940], dur: 0.8 }],
  ],
});
