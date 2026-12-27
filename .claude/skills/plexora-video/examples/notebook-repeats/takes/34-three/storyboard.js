// Three groups: tumor cells pass by image, not by patient. Narration d03. State G3 (both steps open)
const page = scrollEl(UI.main, [[0, scrollTo(nth(-2, step(COMP)), 110)], [10.2, scrollTo(nth(-1, step(COMP)), 110)]], 0.8);
PV.story({
  duration: 13.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 13.4),
  screenPoses: { RES: [950, 480, 1.35] },
  screenCam: [[0, "RES"], [13.4, "RES"]],
  voice: [[0.5, "d03"]],
  captions: [[8.5, 10.4, "Each image counted"], [10.7, 13.0, "Each patient counted"]],
  tracks: page,
  cues: [
    [0.02, { do: "wait", until: () => !!nth(-2, UI.plot(COMP))()?._fullLayout && !!nth(-1, UI.plot(COMP))()?._fullLayout, label: "the pictures", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [7.3, { do: "ring", sel: nth(-2, UI.line(COMP, "Epithelial")), dur: 2.7, focus: false }],
    [11.1, { do: "ring", sel: nth(-1, UI.line(COMP, "Epithelial")), dur: 2.0, focus: false }],
  ],
});
