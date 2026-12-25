// How to read Separation: a coin toss in the middle, two rows in red. Narration c03 c04. State P1
PV.story({
  duration: 23.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 23.0, { from: -1 }),
  screenPoses: { RES: [950, 330, 1.55], NEAR: [900, 320, 1.75], TOP: [930, 270, 1.8] },
  screenCam: [[0, "RES"], [4.0, "RES"], [5.2, "NEAR"], [15.4, "NEAR"], [16.4, "TOP"], [23.0, "TOP"]],
  voice: [[0.6, "c03"], [15.9, "c04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(ASSOC), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.names, dur: 1.8, focus: false }],
    [10.4, { do: "ring", sel: UI.data("chance", 0.485, 0.515, -0.6, 10.6), dur: 2.4, focus: false }],
    [16.1, { do: "ring", sel: UI.zone("two", -0.15, 0, 1.09, 0.185), dur: 5.8, focus: false }],
  ],
});
