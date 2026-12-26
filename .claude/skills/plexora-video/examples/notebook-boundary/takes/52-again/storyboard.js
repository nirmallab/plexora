// 120 px: a thicker edge, the same answer. Narration f02. State K2
const imgs = drive(() => !!UI.view("At the edge")(), () => true);
PV.story({
  duration: 17.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 17.4, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], MAT: [790, 370, 1.8], SAID: [950, 520, 1.5] },
  screenCam: [[0, "RES"], [3.0, "RES"], [4.2, "MAT"], [17.4, "MAT"]],
  voice: [[0.5, "f02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(EDGE), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 800], dur: 0.05 }],
    [3.6, { do: "ring", sel: UI.box(EDGE, "CD4 T cell", "Outer edge"), dur: 4.4, focus: false }], [9.4, { do: "ring", sel: UI.block(EDGE, "tc", "CD4 T cell", "Outer edge", "CD8 T cell", "Outer edge"), dur: 7.0, focus: false }],
  ],
});
