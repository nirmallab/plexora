// Clustering is added, and warns of the slide effect. Narration b01 b02. State A, every step folded
const notice = () => { const b = vis("button", /^Run batch correction before/)(); return b?.parentElement; };
PV.story({
  duration: 12.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 12.4),
  screenPoses: { ON: [800, 470, 1.35], SET: [950, 480, 1.7], NOTE: [950, 440, 1.82] },
  screenCam: [[0, "F"], [1.4, "F"], [2.4, "ON"], [4.6, "ON"], [5.6, "SET"], [12.4, "NOTE"]],
  voice: [[0.5, "b01"], [5.4, "b02"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    ...PV.tap(2.4, UI.tool("cluster"), { move: 1.1 }),
    [4.3, { do: "wait", until: () => !!notice(), label: "step added", max: 30 }],
    [5.8, { do: "ring", sel: notice, dur: 5.6, focus: false }],
    [5.4, { do: "move", to: [1180, 560], dur: 1.0 }],
  ],
});
