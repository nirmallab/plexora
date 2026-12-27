// Twenty neighbors: the same genes, smaller scores. Narration g01. State K3
PV.story({
  duration: 15.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 15.0),
  screenPoses: { RES: [950, 400, 1.45], TOP: [900, 250, 1.8] },
  screenCam: [[0, "RES"], [1.0, "TOP"], [4.6, "TOP"], [5.8, "RES"], [15.0, "RES"]],
  voice: [[0.5, "g01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 700], dur: 0.05 }],
    [1.6, { do: "ring", sel: UI.item(/^Moran's I · 20 nearest/), dur: 2.6, focus: false }], [5.2, { do: "ring", sel: UI.names, dur: 2.4, focus: false }], [8.2, { do: "ring", sel: UI.zone("x", 0, 1.0, 1, 1.1), dur: 1.8, focus: false }],
  ],
});
