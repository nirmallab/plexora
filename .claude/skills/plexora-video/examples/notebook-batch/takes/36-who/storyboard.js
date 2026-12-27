// Nothing to correct: where it says so; then each person, before and after. Narration d04 d05. State B
const page = scrollEl(UI.main, [[0, scrollTo(UI.says(/^Sample mixing rose/), 560)], [7.0, scrollTo(step(BATCH), 110)]], 0.9);
PV.story({
  duration: 18.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 18.0, { from: -1 }),
  screenPoses: { NUM: [900, 560, 1.7], ALL: [1100, 420, 1.3], ROWS: [820, 330, 2.0] },
  screenCam: [[0, "NUM"], [7.0, "NUM"], [7.9, "ALL"], [9.4, "ALL"], [10.4, "ROWS"], [18.0, "ROWS"]],
  voice: [[0.5, "d04"], [7.4, "d05"]],
  tracks(s) { page(s); },
  cues: [
    [0.02, { do: "wait", until: () => settled() && twoUp(), label: "both maps", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1300, 860], dur: 0.05 }],
    [1.0, { do: "ring", sel: UI.says(/^Sample mixing rose/), dur: 5.4, focus: false }],
    ...hit(8.6, UI.view("By batch"), { move: 0.9 }), [8.9, { do: "wait", until: () => settled() && !!UI.who("Crohns_B")(), label: "By batch", max: 240 }], [9.2, { do: "move", to: [1060, 720], dur: 0.8 }],
    [12.4, { do: "ring", sel: UI.zone("rows", -0.17, -0.02, 1.0, 1.02), dur: 4.8, focus: false }],
  ],
});
