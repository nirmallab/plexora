// Every pair of cell types. Narration f02. State H2
PV.story({
  duration: 15.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 15.2, { from: -1 }),
  screenPoses: { RES: [950, 430, 1.45], MAT: [760, 408, 2.2] },
  screenCam: [[0, "RES"], [1.0, "RES"], [2.0, "MAT"], [15.2, "MAT"]],
  voice: [[5.6, "f02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(HOT), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => !!UI.view("Shared hotspots")(), pressed(UI.view("Shared hotspots")), drawn(/How often hotspots meet/), () => true), label: "the matrix", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1330, 860], dur: 0.05 }],
    [2.2, { do: "ring", sel: UI.bar(HOT), dur: 1.8, focus: false }], [4.0, { do: "ring", sel: UI.box(HOT, "T cell", "Epithelial", 4), dur: 1.4, focus: false }],
    [7.2, { do: "ring", sel: UI.box(HOT, "CD4 T cell", "CD8 T cell", 4), dur: 7.4, focus: false }],
  ],
});
