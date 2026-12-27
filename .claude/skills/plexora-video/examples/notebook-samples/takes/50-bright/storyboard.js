// Marker expression by image, inside the macrophages. Narration f01 f02 f03. State P2
TOOL = BRIGHT;
PV.story({
  duration: 51.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 51.2, { at: "bottom-left" }),
  screenPoses: { WIDE: [1152, 560, 1.25], RES: [950, 520, 1.5] },
  screenCam: [[0, "WIDE"], [19.4, "WIDE"], [20.4, "RES"], [51.2, "RES"]],
  voice: [[0.5, "f01"], [17.2, "f02"], [30.9, "f03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(BRIGHT), 110)]]),
  cues: [
    drivenBy("the heatmap"), [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 900], dur: 0.05 }],
    ...tapAt(8.4, UI.view("By image"), { move: 0.7 }), [8.6, { do: "wait", until: () => settled() && /43 images/.test(step(BRIGHT)().innerText), label: "by image", max: 240 }], [9.2, { do: "move", to: [1500, 900], dur: 0.7 }],
    ...tapAt(13.6, UI.side("In cells"), { move: 0.7 }), ...tapAt(14.6, UI.opt("Macrophage"), { move: 0.4, ring: false }), [14.8, { do: "wait", until: () => settled() && /in Macrophage/.test(step(BRIGHT)().innerText), label: "in macrophages", max: 240 }],
    ...tapAt(17.9, UI.side("Order by"), { move: 0.7 }), ...tapAt(18.9, UI.opt("CD163"), { move: 0.4, ring: false }), [19.1, { do: "wait", until: () => settled() && /highest CD163 first/.test(step(BRIGHT)().innerText), label: "in order", max: 240 }], [19.8, { do: "move", to: [1500, 940], dur: 0.6 }],
    [21.4, { do: "ring", sel: UI.box(BRIGHT, "CD163", "CRC_05", 3), dur: 7.6, focus: false }], [22.0, { do: "ring", sel: UI.box(BRIGHT, "CD163", "CRC_34b", 3), dur: 7.0, focus: false }],
    [31.3, { do: "ring", sel: UI.sample("CRC_34b"), dur: 1.9, focus: false }],
    [33.4, { do: "ring", sel: UI.box(BRIGHT, "CD8a", "CRC_34b", 3), dur: 6.4, focus: false }], [34.4, { do: "ring", sel: UI.box(BRIGHT, "CD3e", "CRC_34b", 3), dur: 5.4, focus: false }], [35.5, { do: "ring", sel: UI.box(BRIGHT, "CD20", "CRC_34b", 3), dur: 4.3, focus: false }],
    [40.8, { do: "ring", sel: UI.sample("CRC_34b"), dur: 4.0, focus: false }],
  ],
});
