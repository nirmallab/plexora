// CD8 T cells at the outer edge alone: one test, then each patient. Narration g04. State K4
TOOL = COMP;
PV.story({
  duration: 7.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 7.8, { from: -1 }),
  screenPoses: { ALL: [1182, 420, 1.3], RES: [900, 380, 1.6] },
  screenCam: [[0, "ALL"], [3.0, "ALL"], [4.0, "RES"], [7.8, "RES"]],
  voice: [[0.4, "g04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.view("Samples")() && !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...PV.tap(1.5, UI.view("Samples"), { move: 0.7 }), [2.8, { do: "wait", until: drawn(/in each patient/), label: "the patients", max: 240 }], [3.0, { do: "move", to: [1500, 800], dur: 0.6 }],
  ],
});
