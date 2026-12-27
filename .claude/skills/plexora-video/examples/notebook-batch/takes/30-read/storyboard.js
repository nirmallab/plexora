// Before and after side by side, then the headline. Narration d01 d02. State B
const page = scrollEl(UI.main, [[0, scrollTo(step(BATCH), 110)], [8.3, scrollTo(UI.says(/^Sample mixing rose/), 560)]], 0.9);
PV.story({
  duration: 18.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 18.6),
  screenPoses: { TWO: [950, 440, 1.5], NUM: [900, 560, 1.7] },
  screenCam: [[0, "TWO"], [8.3, "TWO"], [9.3, "NUM"], [18.6, "NUM"]],
  voice: [[0.5, "d01"], [8.9, "d02"]],
  tracks(s) { page(s); },
  cues: [
    [0.02, { do: "wait", until: () => settled() && twoUp(), label: "both maps", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1000, 860], dur: 0.05 }],
    [0.7, { do: "ring", sel: within(BATCH, "*", /^Before correction$/), dur: 1.4, focus: false }], [2.2, { do: "ring", sel: within(BATCH, "*", /^After correction$/), dur: 1.6, focus: false }],
    [10.0, { do: "ring", sel: UI.says(/^Sample mixing rose/), dur: 7.6, focus: false }],
  ],
});
