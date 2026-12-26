// Two patients against eleven: not tested, and said so. Narration g04. State K4
TOOL = COMP;
PV.story({
  duration: 16.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 16.4, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], DOTS: [900, 360, 1.7], SAID: [950, 640, 1.55] },
  screenCam: [[0, "RES"], [2.4, "RES"], [3.6, "DOTS"], [9.8, "DOTS"], [11.0, "SAID"], [16.4, "SAID"]],
  voice: [[0.5, "g04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [10.6, { do: "ring", sel: UI.text(COMP, /too few patients to test/), dur: 5.0, focus: false }],
  ],
});
