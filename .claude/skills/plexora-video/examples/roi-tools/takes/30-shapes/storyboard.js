// Part 1, chapter 3: draw. R: a rectangle round a tumour gland; P: a polygon round the
// small Pan-CK cluster on the left; Lymphoid picked in the list, then F: freehand round
// part of the immune band. Narration d01-d04.
// Take 20's categories are not saved while empty, so the setup makes them again and
// makes Tumour the active one.
const LOOP = [[1400, 930], [1560, 960], [1640, 1060], [1620, 1190], [1520, 1270], [1380, 1280],
              [1250, 1230], [1170, 1120], [1200, 1000], [1290, 940], [1390, 932]];
PV.story({
  duration: 20.4, hd: true,
  async setup(h) {
    await UI.channels(h, [HOECHST, PANCK_G], 0);
    const box = document.querySelector("#roi_category_name");
    for (const name of ["Tumour", "Lymphoid"]) {
      if (!box || UI.row("cat", name)) continue;
      box.value = name; box.dispatchEvent(new Event("input", { bubbles: true }));
      box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      await new Promise((r) => requestAnimationFrame(r));
    }
    UI.catLabel("Tumour")()?.click();
  },
  hud: hud(P1, 4, [[0.4, 3, "Draw"]], 20.4),
  screenPoses: { VIEW: [1150, 560, 1.25] },
  screenCam: [[0, "F"], [0.4, "F"], [1.3, "VIEW"], [9.6, "VIEW"], [10.3, "F"], [12.2, "F"], [12.8, "VIEW"], [16.3, "VIEW"], [17.0, "F"]],
  imagePoses: { whole: [1033, 1033, 3110], draw: [1100, 800, 1700] },
  imageCam: [[0, "whole"], [0.2, "whole"], [1.4, "draw"]],
  voice: [[0.6, "d01"], [3.6, "d02"], [12.0, "d03"], [16.4, "d04"]],
  captions: [[1.0, 3.4, "R  rectangle"], [3.9, 9.8, "P  polygon   ·   Enter closes it"], [12.3, 16.0, "F  freehand"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [1.0, { do: "key", key: "r" }],
    [1.0, { do: "ring", sel: "#roi_tool_rectangle", dur: 1.2 }],
    ...drag(1.6, UI.at(1020, 380), UI.at(1280, 590), { move: 0.8, carry: 1.0 }),
    [3.9, { do: "key", key: "p" }],
    [3.9, { do: "ring", sel: "#roi_tool_polygon", dur: 1.2 }],
    ...corners(4.3, [[260, 820], [380, 785], [485, 850], [475, 995], [360, 1035], [250, 960]].map(([x, y]) => UI.at(x, y))),
    [9.3, { do: "key", key: "Enter" }],
    // "Each new ROI ..." -- first Lymphoid, the category the freehand shape goes in
    ...PV.tap(10.2, UI.catLabel("Lymphoid"), { move: 0.9 }),
    [12.3, { do: "key", key: "f" }],
    [12.3, { do: "ring", sel: "#roi_tool_freehand", dur: 1.2 }],
    ...drag(12.7, UI.at(...LOOP[0]), LOOP.slice(1).map(([x, y]) => UI.at(x, y)), { move: 0.7, carry: 2.4 }),
    [16.6, { do: "ring", sel: "#roi_category_list", dur: 2.6 }],
    [16.8, { do: "move", to: UI.itemLabel("Tumour 1"), dur: 1.0 }],
  ],
});
