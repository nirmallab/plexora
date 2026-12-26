// Toward cell types: the same picture, cell types along the bottom. Narration f02 (f01 is still speaking). State K1
PV.story({
  duration: 14.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 14.6, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], MAT: [790, 440, 1.75] },
  screenCam: [[0, "RES"], [2.6, "RES"], [3.8, "MAT"], [14.6, "MAT"]],
  voice: [[4.2, "f02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(POLAR), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(POLAR)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 760], dur: 0.05 }],
    [0.4, { do: "ring", sel: UI.zone("under", 0, 1.0, 1, 1.13), dur: 2.2, focus: false }], [4.8, { do: "ring", sel: UI.box(POLAR, "PD-L1", "CD8 T cell"), dur: 6.0, focus: false }],
  ],
});
