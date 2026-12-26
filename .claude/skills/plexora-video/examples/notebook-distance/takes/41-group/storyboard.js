// The images group by group, and the distance itself. Narration e03. State D1, By image opened off film
PV.story({
  duration: 11.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 11.0, { from: -1 }),
  screenPoses: { SIDE: [1220, 440, 1.37] },
  screenCam: [[0, "SIDE"], [11.0, "SIDE"]],
  voice: [[0.5, "e03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => !!UI.view("By image")(), () => press(UI.view("By image")()), drawn(/in each image/), () => { const b = UI.acc("Data")(); return b.getAttribute("aria-expanded") === "true" || (press(b), false); }, () => true), label: "By image", max: 60 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 900], dur: 0.05 }],
    ...PV.tap(0.8, UI.side("Group images by"), { move: 0.8 }), ...PV.tap(2.1, UI.opt("MMR"), { move: 0.6, ring: false }),
    [3.4, { do: "wait", until: drawn(/by MMR/), label: "grouped", max: 60 }],
    ...PV.tap(5.0, within(DIST, "button", /^As measured$/), { move: 0.9 }),
    [6.8, { do: "wait", until: drawn(/Median distance \(px\) in each image/), label: "as measured", max: 60 }],
    [7.0, { do: "move", to: [1240, 940], dur: 0.8 }],
  ],
});
