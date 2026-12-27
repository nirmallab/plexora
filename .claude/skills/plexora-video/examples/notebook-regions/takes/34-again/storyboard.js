// What is left: Treg and CD4 T cell. Narration d03. State R2
PV.story({
  duration: 19.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 19.6, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.4], LEFT: [790, 439, 1.55] },
  screenCam: [[0, "RES"], [0.8, "RES"], [1.8, "LEFT"], [19.6, "LEFT"]],
  voice: [[0.5, "d03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMPO), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "the plot", max: 200 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [4.6, { do: "ring", sel: UI.line(COMPO, "Treg"), dur: 5.6, focus: false }], [5.4, { do: "ring", sel: UI.line(COMPO, "CD4 T cell"), dur: 4.8, focus: false }],
    [10.6, { do: "ring", sel: UI.pcol, dur: 1.8, focus: false }], [12.9, { do: "ring", sel: UI.line(COMPO, "CD8 T cell"), dur: 5.8, focus: false }],
  ],
});
