// That neighborhood on the tissue, in a patient whose cancer did not come back. Narration f09. State VN
PV.story({
  duration: 7.0, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 7.0, { from: -1, at: "top" }),
  screenPoses: { A: [1090, 560, 1.22], B: [1150, 550, 1.4] },
  screenCam: [[0, "A"], [7.0, "B"]],
  voice: [[0.5, "f09"]],
  captions: [[0.3, 6.8, "Did not come back"]],
  cues: [[0.02, { do: "wait", until: drive(...only("B cell + CD4 T cell")), label: "the neighborhood", max: 300 }]],
});
