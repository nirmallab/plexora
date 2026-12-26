// A square, then See in tissue: CD4 and CD8 T cells, their links and the glow. Narration e01 e02. State J1
PV.story({
  duration: 26.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 26.0),
  screenPoses: { MAT: [760, 400, 1.9], ALL: [950, 430, 1.4], IMG: [880, 470, 1.75], NEAR: [905, 300, 3.4] },
  screenCam: [[0, "MAT"], [10.8, "MAT"], [10.9, "ALL"], [11.8, "ALL"], [13.0, "NEAR"], [16.6, "NEAR"], [18.0, "IMG"], [26.0, "IMG"]],
  voice: [[0.5, "e01"], [12.0, "e02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1190, 760], dur: 0.05 }],
    [3.2, { do: "move", to: UI.square(INTER, "CD4 T cell", "CD8 T cell"), dur: 1.0 }], [4.5, { do: "click" }],
    ...PV.tap(8.6, UI.menu(/^See in tissue$/), { move: 0.9, ring: false }),
    [10.8, { do: "wait", until: () => imageUp(INTER)() && /neighbor pairs within/.test(step(INTER)().innerText), label: "the image", max: 90 }],
    [10.9, { do: "move", to: [1240, 900], dur: 0.6 }],
  ],
});
