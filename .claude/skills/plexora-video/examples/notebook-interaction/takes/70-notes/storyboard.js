// The numbers check: the note under the full list. Narration h01. State J2
TOOL = COMP;
const said = UI.text(COMP, /^Check the numbers first/);
PV.story({
  duration: 21.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 21.4),
  screenPoses: { TOP: [950, 270, 1.6], NOTE: [950, 560, 1.75] },
  screenCam: [[0, "TOP"], [6.4, "TOP"], [7.6, "NOTE"], [21.4, "NOTE"]],
  voice: [[0.5, "h01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)], [6.4, scrollTo(UI.text(COMP, /^Suggestions and notes/), 470)]], 1.1),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 900], dur: 0.05 }],
    [2.6, { do: "ring", sel: UI.line(COMP, "CD8 T cell next to CD8 T cell"), dur: 3.4, focus: false }],
    ...PV.tap(8.0, UI.text(COMP, /^Suggestions and notes/), { move: 1.0, ring: false }),
    [10.2, { do: "ring", sel: said, dur: 10.0, focus: false }],
  ],
});
