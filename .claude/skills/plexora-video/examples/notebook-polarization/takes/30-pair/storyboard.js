// One square: its color, then image by image, group by group. Narration d01 d02 d03. State K0
PV.story({
  duration: 34.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 34.6),
  screenPoses: { MAT: [790, 440, 1.75], SIDE: [1130, 440, 1.3], GRID: [940, 430, 1.6] },
  screenCam: [[0, "MAT"], [6.2, "MAT"], [7.3, "SIDE"], [10.2, "SIDE"], [11.3, "MAT"], [17.0, "MAT"], [18.2, "GRID"], [26.8, "GRID"], [27.8, "SIDE"], [34.6, "SIDE"]],
  voice: [[0.5, "d01"], [13.9, "d02"], [27.6, "d03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(POLAR), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 760], dur: 0.05 }],
    [2.6, { do: "ring", sel: UI.box(POLAR, "PD-1", "PD-L1"), dur: 4.0, focus: false }],
    ...PV.tap(6.9, UI.acc("Display"), { move: 0.8 }), [8.4, { do: "wait", until: () => !!UI.sig(), label: "Display", max: 60 }], ...PV.tap(8.6, UI.sig, { move: 0.7 }),
    [10.2, { do: "wait", until: () => drawn()() && !/not significant across/.test(step(POLAR)().innerText), label: "the colors", max: 60 }],
    [10.9, { do: "ring", sel: UI.box(POLAR, "PD-1", "PD-L1"), dur: 2.6, focus: false }],
    [13.0, { do: "move", to: UI.square(POLAR, "PD-1", "PD-L1"), dur: 0.9 }], [14.1, { do: "click" }], ...PV.tap(15.1, UI.menu(/^This marker in each image$/), { move: 0.8, ring: false }),
    [16.8, { do: "wait", until: drawn(/PD-1 pointing[^\n]*in each image/), label: "By image", max: 60 }], [17.0, { do: "move", to: [1240, 860], dur: 0.7 }],
    [19.4, { do: "ring", sel: UI.line(POLAR, "PD-L1", 1.001), dur: 7.4, focus: false }],
    [25.6, { do: "call", fn: () => { press(UI.acc("Data")()); } }],
    [28.0, { do: "ring", sel: UI.side("Group images by"), dur: 2.6, focus: false }], [31.0, { do: "ring", sel: UI.side("Cells"), dur: 3.0, focus: false }],
  ],
});
