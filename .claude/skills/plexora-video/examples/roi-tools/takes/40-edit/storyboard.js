// Part 1, chapter 4: edit and save. V; the rectangle moved and a corner dragged; renamed
// by a double-click; locked from its menu (its row shows the lock); Command Z; Done ->
// Saved. Narration e01-e06.
PV.story({
  duration: 22.4, hd: true,
  async setup(h) {
    await UI.channels(h, [HOECHST, PANCK_G], 0);
    document.querySelectorAll('#roi_category_list .roi-cat[aria-expanded="false"] .roi-cat-chevron').forEach((b) => b.click());
  },
  hud: hud(P1, 4, [[0.4, 4, "Edit and save"]], 22.4),
  screenPoses: { VIEW: [1150, 560, 1.25], PANEL: [200, 420, 2.0], BAR: [1240, 120, 2.0] },
  screenCam: [[0, "F"], [0.3, "F"], [1.0, "VIEW"], [5.8, "VIEW"], [6.5, "PANEL"], [14.2, "PANEL"], [15.0, "F"], [17.4, "F"], [18.0, "BAR"], [21.2, "BAR"], [22.0, "F"]],
  imagePoses: { draw: [1100, 800, 1700] },
  imageCam: [[0, "draw"]],
  voice: [[0.4, "e01"], [4.0, "e02"], [6.2, "e03"], [9.0, "e04"], [14.6, "e05"], [17.6, "e06"]],
  captions: [[0.8, 3.8, "V  select"], [14.8, 17.2, "⌘Z  undo"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [0.8, { do: "key", key: "v" }],
    ...PV.tap(1.0, UI.at(1150, 485), { move: 0.8, ring: false }),
    ...drag(2.3, UI.at(1150, 485), UI.at(1190, 515), { move: 0.3, carry: 0.9 }),
    // "Drag a corner to reshape it."
    ...drag(4.1, UI.at(1320, 620), UI.at(1370, 690), { move: 0.7, carry: 0.9 }),
    // "Double-click a name to rename it."
    [6.4, { do: "move", to: UI.itemLabel("Tumour 1"), dur: 0.8 }],
    [7.3, { do: "click", count: 2 }],
    [7.7, { do: "key", key: "Meta+a" }],
    [7.8, { do: "type", text: "Gland edge", cps: 15 }],
    [8.6, { do: "key", key: "Enter" }],
    // "Lock an ROI from its menu ..."
    ...PV.tap(9.3, UI.inItem("Gland edge", ".roi-row-more"), { move: 0.7, ring: false }),
    ...PV.tap(10.5, UI.menuItem("Lock"), { move: 0.5 }),
    [11.6, { do: "ring", sel: () => UI.row("item", "Gland edge"), dur: 2.4 }],
    // "Command Z undoes the last change."
    [15.2, { do: "key", key: "Meta+z" }],
    [15.4, { do: "ring", sel: "#roi_undo", dur: 1.6 }],
    // "Press Done. The ROIs are saved with the project."
    ...PV.tap(17.8, UI.done, { move: 0.9 }),
  ],
});
