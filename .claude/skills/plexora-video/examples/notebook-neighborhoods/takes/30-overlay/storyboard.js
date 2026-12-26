// Image overlay on CRC_01: ten, six, and the border. Narration d01 d02. State N1
PV.story({
  duration: 21.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 21.4),
  screenPoses: { ALL: [1150, 470, 1.25], IMG: [950, 455, 1.6], EDGE: [745, 470, 2.7] },
  screenCam: [[0, "ALL"], [7.2, "ALL"], [8.4, "IMG"], [12.6, "IMG"], [14.4, "EDGE"], [21.4, "EDGE"]],
  voice: [[0.5, "d01"], [16.1, "d02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NICHE), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1525, 760], dur: 0.05 }],
    ...PV.tap(4.6, UI.view("Image\\s*overlay"), { move: 1.0 }),
    [6.4, { do: "wait", until: () => imageUp(NICHE)() && !!UI.leg("domain_10")(), label: "the image", max: 120 }],
    [6.6, { do: "move", to: [1525, 900], dur: 0.8 }],
    [9.4, { do: "ring", sel: UI.leg("domain_10"), dur: 1.6, focus: false }], [11.0, { do: "ring", sel: UI.leg("domain_6"), dur: 2.0, focus: false }],
  ],
});
