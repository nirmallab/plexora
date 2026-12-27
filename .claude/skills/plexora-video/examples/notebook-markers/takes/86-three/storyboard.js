// Three groups: three against three. Narration i04. State G3
TOOL = COMP;
PV.story({
  duration: 11.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(8, 11.6, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.35], SAID: [950, 760, 1.5] },
  screenCam: [[0, "RES"], [6.6, "RES"], [7.6, "SAID"], [11.6, "SAID"]],
  voice: [[0.4, "i04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [1.4, { do: "ring", sel: UI.zone("cols", 0, -0.05, 1, 1), dur: 2.6, focus: false }],
    [7.6, { do: "ring", sel: UI.text(COMP, /^Too few patients to show a difference/), dur: 3.2, focus: false }],
  ],
});
