// The tissue: a dMMR tumor, its CD8 T cells in red. The rest of c07. State V
PV.story({
  duration: 5.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 5.6, { from: -1, at: "top" }),
  screenPoses: { A: [1090, 560, 1.22], B: [1150, 550, 1.4] },
  screenCam: [[0, "A"], [5.6, "B"]],
  captions: [[0.3, 5.4, "Can't repair (dMMR)"]],
  cues: [[0.02, { do: "wait", until: drive(...only("CD8 T cell")), label: "CD8 T cells", max: 300 }]],
});
