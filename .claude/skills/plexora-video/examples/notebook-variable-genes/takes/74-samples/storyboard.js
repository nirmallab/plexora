// Every patient's score. Narration h03. State K4
TOOL = COMP;
PV.story({
  duration: 15.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 15.0, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], RES: [880, 380, 1.6] },
  screenCam: [[0, "ALL"], [1.8, "ALL"], [3.0, "RES"], [15.0, "RES"]],
  voice: [[0.5, "h03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.view("Samples")() && !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...PV.tap(0.3, UI.view("Samples"), { move: 0.7 }), [1.6, { do: "wait", until: drawn(/in each patient/), label: "the patients", max: 240 }], [1.8, { do: "move", to: [1240, 860], dur: 0.6 }],
    [3.6, { do: "ring", sel: UI.data("hi", 0.72, 1.28, 0.42, 0.77), dur: 1.7, focus: false }], [5.6, { do: "ring", sel: UI.data("lo", 0.72, 1.28, -0.02, 0.18), dur: 2.6, focus: false }], [8.4, { do: "ring", sel: UI.data("he", -0.28, 0.28, 0.05, 0.27), dur: 2.4, focus: false }],
  ],
});
