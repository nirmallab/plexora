// Part 2, chapter 1: magic select. Pan-CK on the glands; E; a box round one gland (Add:
// a new ROI); Click, and one click on a gland lumen (wider view: Click needs the whole
// structure on screen). Narration l01-l04.
// Glands is made in the setup (a category is kept once it has an ROI).
PV.story({
  duration: 21.0, hd: true,
  async setup(h) {
    await UI.channels(h, [HOECHST, PANCK], 1);
    const box = document.querySelector("#roi_category_name");
    if (box && !UI.row("cat", "Glands")) {
      box.value = "Glands"; box.dispatchEvent(new Event("input", { bubbles: true }));
      box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    }
    // Colours follow the list's order and Lymphoid already took green: amber reads over red Pan-CK.
    const c = UI.roi(), cat = c?.store.categories.find((k) => k.label === "Glands");
    if (cat && cat.color !== "#f3b845") c.updateCategory(cat.id, { color: "#f3b845" });
  },
  hud: hud(P2, 5, [[0.4, 1, "Magic select"]], 21.0),
  screenPoses: { VIEW: [1150, 560, 1.2], BAR: [1240, 130, 2.0] },
  screenCam: [[0, "F"], [3.6, "F"], [4.4, "VIEW"], [9.8, "VIEW"], [10.5, "BAR"], [13.4, "BAR"], [14.2, "VIEW"], [20.6, "VIEW"]],
  imagePoses: { draw: [1100, 800, 1700], glands: [1840, 830, 760], lumen: [1350, 650, 1150] },
  imageCam: [[0, "draw"], [1.0, "draw"], [3.6, "glands", 1.3], [13.6, "glands"], [15.2, "lumen"]],
  voice: [[0.4, "l01"], [5.8, "l02"], [10.0, "l03"], [15.8, "l04"]],
  captions: [[6.0, 9.6, "E  magic select   ·   Box"], [15.9, 18.9, "Click"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [3.9, { do: "move", to: UI.at(1760, 890), dur: 1.0 }],
    [6.2, { do: "key", key: "e" }],
    [6.2, { do: "ring", sel: "#roi_tool_magic", dur: 1.6 }],
    ...drag(7.3, UI.at(1680, 772), UI.at(1842, 1006), { move: 0.8, carry: 1.0 }),
    // "In Add, every mark makes a new ROI."
    [11.2, { do: "ring", sel: ".plx-magic-mode.is-new", dur: 2.0 }],
    ...PV.tap(15.9, '.plx-draw-bar-mode[data-magic-tool="click"]', { move: 0.9 }),
    ...PV.tap(17.4, UI.at(1187, 511), { move: 0.9, ring: false }),
  ],
});
