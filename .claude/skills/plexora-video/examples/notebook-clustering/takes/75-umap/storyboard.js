// The UMAP of the named cells. Narration g02. State N
PV.story({
  duration: 10.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 10.4, { from: -1 }),
  screenPoses: { ON: [945, 545, 1.42], IN: [860, 520, 1.62] },
  screenCam: [[0, "ON"], [1.0, "ON"], [9.6, "IN"], [10.4, "IN"]],
  voice: [[0.5, "g02"]],
  tracks: scrollEl(UI.main, [[0, 386]]),
  cues: [
    [0, { do: "cursor", show: true }],
    [2.6, { do: "move", to: [1010, 480], dur: 1.2 }],
    [6.2, { do: "move", to: [660, 720], dur: 1.4 }],
    [8.2, { do: "move", to: [700, 520], dur: 1.0 }],
  ],
});
