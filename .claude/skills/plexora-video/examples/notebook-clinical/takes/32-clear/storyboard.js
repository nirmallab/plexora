// That neighborhood in a patient whose cancer did not come back. Narration d02. State VN
PV.story({
  duration: 5.0, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 5.0, { from: -1 }),
  screenPoses: { A: [1090, 560, 1.22], B: [1150, 550, 1.4] },
  screenCam: [[0, "A"], [5.0, "B"]],
  voice: [[0.5, "d02"]],
  captions: [[0.3, 4.8, "Did not come back"]],
  cues: [[0.02, { do: "wait", until: drive(...only("B cell + CD4 T cell")), label: "the neighborhood", max: 300 }]],
});
