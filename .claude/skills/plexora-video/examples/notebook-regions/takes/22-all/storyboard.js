// Every type against the stroma: the tumor cells up, all else down. Narration c02. State R1
PV.story({
  duration: 14.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 14.6, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.4], LEFT: [800, 455, 1.45] },
  screenCam: [[0, "RES"], [0.8, "RES"], [1.8, "LEFT"], [14.6, "LEFT"]],
  voice: [[0.5, "c02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMPO), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "the plot", max: 200 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [2.9, { do: "ring", sel: UI.data("more", 0.25, 11, -0.5, 10.5), dur: 1.8, focus: false }], [4.9, { do: "ring", sel: UI.data("less", -9, -0.25, -0.5, 10.5), dur: 1.6, focus: false }],
    [6.8, { do: "ring", sel: UI.line(COMPO, "Epithelial"), dur: 1.5, focus: false }], [8.4, { do: "ring", sel: UI.zone("rest", -0.4, 0.1, 1.25, 1), dur: 3.2, focus: false }],
  ],
});
