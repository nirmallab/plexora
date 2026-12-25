// On the tissue: CD4 T cells and regulatory T cells next to each other. Narration f05 f06. State I1
PV.story({
  duration: 19.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 19.6),
  screenPoses: { ALL: [1130, 420, 1.3], IMG: [835, 500, 1.6], CLUSTER: [1035, 420, 3.0] },
  screenCam: [[0, "ALL"], [2.4, "ALL"], [3.5, "IMG"], [6.8, "IMG"], [8.2, "CLUSTER"], [12.2, "CLUSTER"], [13.8, "IMG"], [19.6, "IMG"]],
  voice: [[0.4, "f05"], [12.6, "f06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.view("Image overlay")(), label: "the sidebar", max: 30 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 640], dur: 0.05 }],
    ...PV.tap(0.4, UI.view("Image overlay"), { move: 0.9 }),
    [2.2, { do: "wait", until: () => imageUp(INTER)() && /neighbor pairs/.test(step(INTER)().innerText), label: "the image", max: 60 }],
    [2.5, { do: "move", to: [1190, 860], dur: 0.9 }],
    [3.8, { do: "ring", sel: () => UI.chip(INTER, 0)()?.parentElement, dur: 2.6, focus: false }],
  ],
});
