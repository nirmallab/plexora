// Part 2, chapter 2: extend and subtract. Glands 1 selected; Extend + Box over the gland
// above it (one ROI); Subtract + Lasso round its lower lobe (Paint would take the
// whole gland: a painted object is outlined whole, then taken away); Shift swaps the two for one
// mark; Done. Narration m01-m04.
PV.story({
  duration: 18.6, hd: true,
  async setup(h) {
    await UI.channels(h, [HOECHST, PANCK], 1);
    document.querySelectorAll('#roi_category_list .roi-cat[aria-expanded="false"] .roi-cat-chevron').forEach((b) => b.click());
  },
  hud: hud(P2, 5, [[0.4, 2, "Extend and subtract"]], 18.6),
  screenPoses: { VIEW: [1150, 560, 1.2], BAR: [1240, 130, 2.0], PANEL: [200, 460, 1.8] },
  screenCam: [[0, "F"], [0.3, "F"], [1.0, "PANEL"], [2.0, "PANEL"], [2.7, "BAR"], [4.6, "BAR"], [5.3, "VIEW"], [8.4, "VIEW"],
              [9.0, "BAR"], [10.4, "BAR"], [11.0, "VIEW"], [14.0, "VIEW"], [14.6, "BAR"], [17.8, "BAR"]],
  imagePoses: { glands: [1840, 830, 760] },
  imageCam: [[0, "glands"]],
  voice: [[0.4, "m01"], [4.2, "m02"], [8.4, "m03"], [13.6, "m04"]],
  captions: [[13.8, 17.2, "⇧  swaps Extend and Subtract"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [0.5, { do: "key", key: "e" }],
    ...PV.tap(0.8, UI.itemLabel("Glands 1"), { move: 0.8, ring: false }),
    ...PV.tap(2.6, ".plx-magic-mode.is-add", { move: 0.8 }),
    ...PV.tap(3.9, '.plx-draw-bar-mode[data-magic-tool="box"]', { move: 0.5, ring: false }),
    ...drag(5.2, UI.at(1740, 615), UI.at(1926, 800), { move: 0.8, carry: 1.0 }),
    // "Subtract takes a part away. Here, draw round it."
    ...PV.tap(8.7, ".plx-magic-mode.is-remove", { move: 0.8 }),
    ...PV.tap(9.9, '.plx-draw-bar-mode[data-magic-tool="lasso"]', { move: 0.5, ring: false }),
    ...drag(10.9, UI.at(1688, 920), [[1760, 900], [1835, 920], [1848, 990], [1760, 1004], [1690, 990], [1688, 920]].map(([x, y]) => UI.at(x, y)), { move: 0.6, carry: 1.4 }),
    [14.6, { do: "ring", sel: ".plx-magic-modes", dur: 2.4 }],
    ...PV.tap(16.6, UI.done, { move: 0.8 }),
  ],
});
