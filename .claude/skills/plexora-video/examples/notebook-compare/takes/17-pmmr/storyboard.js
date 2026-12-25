// A pMMR tumor: hardly any. Narration c08. State V
PV.story({
  duration: 4.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 4.6, { from: -1, at: "top" }),
  screenPoses: { A: [1090, 560, 1.22], B: [1150, 550, 1.4] },
  screenCam: [[0, "A"], [4.6, "B"]],
  voice: [[0.6, "c08"]],
  captions: [[0.3, 4.4, "Can repair (pMMR)"]],
  cues: [[0.02, { do: "wait", until: drive(...only("CD8 T cell")), label: "CD8 T cells", max: 300 }]],
});
