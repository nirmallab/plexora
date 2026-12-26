// One square opened: every patient's line, the middle one, the band. Narration d01 d02. State G1
PV.story({
  duration: 21.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 21.6),
  screenPoses: { MAT: [930, 452, 1.62], RES: [950, 400, 1.5], NEAR: [900, 398, 1.85] },
  screenCam: [[0, "MAT"], [2.6, "MAT"], [3.4, "RES"], [10.4, "RES"], [11.6, "NEAR"], [21.6, "NEAR"]],
  voice: [[0.5, "d01"], [9.9, "d02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(GRAD)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    [0.2, { do: "move", to: UI.square(GRAD, "PD-L1", "Macrophage"), dur: 0.7 }], [1.1, { do: "click" }], ...PV.tap(1.7, UI.menu(/^Against distance$/), { move: 0.6, ring: false }),
    [2.9, { do: "wait", until: drawn(/PD-L1 in Macrophage against distance/), label: "Against distance", max: 90 }], [3.0, { do: "move", to: [1240, 940], dur: 0.7 }],
    [6.2, { do: "ring", sel: UI.curve("mid", "Median"), dur: 2.6, focus: false }],
    [12.6, { do: "ring", sel: UI.curve("mid", "Median"), dur: 4.0, focus: false }],
  ],
});
