// The first bar is blue now; the note. Narration c07. State P
TOOL = PCAN;
const ready = drive(() => !!UI.view("How many")(), pressed(UI.view("How many")), () => !!UI.plot(PCAN)()?._fullLayout?.yaxis && /What each component explains/.test(step(PCAN)().innerText));
PV.story({
  duration: 12.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 12.8, { from: -1 }),
  screenPoses: { PLOT: [930, 400, 1.55], SAID: [890, 640, 1.7] },
  screenCam: [[0, "PLOT"], [2.4, "PLOT"], [3.4, "SAID"], [12.8, "SAID"]],
  voice: [[0.5, "c07"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(PCAN), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "How many", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 900], dur: 0.05 }],
    [0.5, { do: "ring", sel: UI.data("b1", 0.52, 1.48, 0, 5.75), dur: 1.8, focus: false }],
    ...hit(3.4, within(PCAN, "button, summary, [role=button]", /^Suggestions and notes/), { move: 0.9 }), [3.9, { do: "move", to: [1240, 940], dur: 0.7 }],
    [4.4, { do: "ring", sel: UI.text(PCAN, /0\.63/), dur: 5.0, focus: false }],
  ],
});
