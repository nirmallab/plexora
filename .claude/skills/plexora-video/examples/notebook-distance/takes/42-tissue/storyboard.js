// A dark square, then See in tissue: every CD8 T cell to its nearest tumor cell in CRC_34. Narration e04 e05. State D1, By image opened off film
PV.story({
  duration: 23.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 23.4),
  screenPoses: { LOW: [960, 600, 1.7], ALL: [950, 430, 1.4], IMG: [880, 470, 1.75], NEAR: [850, 520, 2.6] },
  screenCam: [[0, "LOW"], [5.6, "LOW"], [5.7, "ALL"], [6.6, "ALL"], [7.8, "IMG"], [13.0, "IMG"], [14.4, "NEAR"], [17.4, "NEAR"], [18.8, "IMG"], [23.4, "IMG"]],
  voice: [[0.5, "e04"], [6.8, "e05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => !!UI.view("By image")(), () => press(UI.view("By image")()), drawn(/in each image/), () => { const b = UI.acc("Data")(); return b.getAttribute("aria-expanded") === "true" || (press(b), false); }, () => true), label: "By image", max: 60 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 900], dur: 0.05 }],
    [0.9, { do: "move", to: UI.square(DIST, "CD8 T cell to Epithelial", "CRC_34"), dur: 1.0 }], [2.1, { do: "click" }],
    ...PV.tap(3.6, UI.menu(/^See in tissue$/), { move: 0.7, ring: false }),
    [5.6, { do: "wait", until: () => imageUp(DIST)() && /in CRC_34\./.test(step(DIST)().innerText), label: "the image", max: 120 }],
    [5.7, { do: "move", to: [1240, 900], dur: 0.6 }],
    [10.0, { do: "ring", sel: UI.text(DIST, /^Distance \(px\)/), dur: 2.6, focus: false }],
  ],
});
