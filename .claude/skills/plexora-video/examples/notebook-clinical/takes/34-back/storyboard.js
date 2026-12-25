// ... and in one whose cancer did. Narration d03. State VN
PV.story({
  duration: 4.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 4.4, { from: -1 }),
  screenPoses: { A: [1090, 560, 1.22], B: [1150, 550, 1.4] },
  screenCam: [[0, "A"], [4.4, "B"]],
  voice: [[0.5, "d03"]],
  captions: [[0.3, 4.2, "Came back"]],
  cues: [[0.02, { do: "wait", until: drive(...only("B cell + CD4 T cell")), label: "the neighborhood", max: 300 }]],
});
