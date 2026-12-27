// The zone against chance, two groups. Narration g02. State P3
TOOL = COMP;
PV.story({
  duration: 17.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 17.6, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], TOP: [950, 370, 1.65] },
  screenCam: [[0, "RES"], [1.6, "RES"], [2.6, "TOP"], [11.0, "TOP"], [12.0, "RES"], [17.6, "RES"]],
  voice: [[0.5, "g02"]],
  captions: [[3.4, 9.8, "dMMR: repair is broken · pMMR: repair works"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [3.2, { do: "ring", sel: UI.line(COMP, "All 3 together"), dur: 6.8, focus: false }],
    [10.5, { do: "ring", sel: UI.zone("pairs", -0.205, 0.27, 1.1, 1), dur: 1.5, focus: false }],
    [12.2, { do: "ring", sel: UI.text(COMP, /^All 3 together: share the same spots.*below 0\.05\.$/s), dur: 4.6, focus: false }],
  ],
});
