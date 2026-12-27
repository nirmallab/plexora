// Three groups, a p in each square; then Values, for one gene named first. Narration h04. State K5
TOOL = COMP;
PV.story({
  duration: 18.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 18.6, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.35], TOP: [950, 340, 1.55] },
  screenCam: [[0, "RES"], [9.4, "RES"], [10.4, "TOP"], [18.6, "TOP"]],
  voice: [[0.5, "h04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [1.6, { do: "ring", sel: UI.zone("cols", 0, -0.05, 1, 1), dur: 2.0, focus: false }], [4.8, { do: "ring", sel: UI.zone("sq", 0, 0, 1, 0.3), dur: 2.8, focus: false }],
    ...PV.tap(10.2, UI.gear, { move: 0.7 }), [11.4, { do: "wait", until: () => !!UI.row(COMP, "Values")(), label: "the settings", max: 60 }], [12.0, { do: "ring", sel: UI.row(COMP, "Values"), dur: 5.0, focus: false }],
  ],
});
