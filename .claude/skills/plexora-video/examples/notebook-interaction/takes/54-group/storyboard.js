// The images group by group: MMR. Narration f04. State J1, By image opened off film
PV.story({
  duration: 15.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 15.2, { from: -1 }),
  screenPoses: { SIDE: [1220, 440, 1.37], GRID: [940, 470, 1.62] },
  screenCam: [[0, "SIDE"], [6.4, "SIDE"], [7.6, "GRID"], [15.2, "GRID"]],
  voice: [[0.5, "f04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => !!UI.view("By image")(), () => press(UI.view("By image")()), drawn(/in each image/), () => { const b = UI.acc("Data")(); return b.getAttribute("aria-expanded") === "true" || (press(b), false); }, () => true), label: "By image", max: 60 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 900], dur: 0.05 }],
    ...PV.tap(1.2, UI.side("Group images by"), { move: 1.0 }), ...PV.tap(3.8, UI.opt("MMR"), { move: 0.7, ring: false }),
    [5.4, { do: "wait", until: drawn(/by MMR/), label: "grouped", max: 60 }],
    [5.6, { do: "move", to: [1500, 900], dur: 0.8 }],
  ],
});
