// OLFM4 in every patient. Narration i03. State G2
TOOL = COMP;
PV.story({
  duration: 15.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(8, 15.8, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], RES: [880, 380, 1.6] },
  screenCam: [[0, "ALL"], [1.8, "ALL"], [3.0, "RES"], [15.8, "RES"]],
  voice: [[0.5, "i03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.view("Samples")() && !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...hit(1.1, UI.view("Samples"), { move: 0.7 }), [1.6, { do: "wait", until: drawn(/in each patient/), label: "the patients", max: 240 }], [1.8, { do: "move", to: [1240, 860], dur: 0.6 }],
    [3.0, { do: "ring", sel: UI.data("hi", 0.72, 1.28, 0.69, 1.01), dur: 1.6, focus: false }], [4.6, { do: "ring", sel: UI.data("he", -0.28, 0.28, 0.53, 0.66), dur: 1.6, focus: false }],
    [11.4, { do: "ring", sel: UI.data("he3", -0.28, 0.28, 0.53, 0.66), dur: 1.8, focus: false }],
  ],
});
