// Part 1, chapter 2: categories. Tumour and Lymphoid typed into the category box; a
// click on a category makes it the one drawn into. Narration c01-c03.
PV.story({
  duration: 12.6, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST, PANCK_G], 0); },
  hud: hud(P1, 4, [[0.4, 2, "Categories"]], 12.6),
  screenPoses: { PANEL: [200, 380, 2.2] },
  screenCam: [[0, "F"], [0.4, "F"], [1.3, "PANEL"], [11.8, "PANEL"], [12.6, "F"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "c01"], [5.0, "c02"], [9.0, "c03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.9, UI.catName, { move: 0.9, ring: false }),
    [2.3, { do: "type", text: "Tumour", cps: 14 }],
    [3.3, { do: "key", key: "Enter" }],
    ...PV.tap(5.2, UI.catName, { move: 0.6, ring: false }),
    [6.1, { do: "type", text: "Lymphoid", cps: 14 }],
    [7.0, { do: "key", key: "Enter" }],
    [7.5, { do: "ring", sel: "#roi_category_list", dur: 1.4 }],
    // "Click a category to draw into it."
    ...PV.tap(9.1, UI.catLabel("Tumour"), { move: 0.8 }),
  ],
});
