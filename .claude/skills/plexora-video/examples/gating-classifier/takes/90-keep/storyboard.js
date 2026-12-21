// Part 1, chapter 9: keeping gates. Saved with the project (autosave on release);
// ... -> Save gate version (toast); Download Gates / Load Gates; the eraser and
// ... -> Clear all gates pointed at, not pressed. Narration j01-j04.
PV.story({
  duration: 19.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.gate(h, "Pan-CK", [GATES["Pan-CK"], full(h, "Pan-CK")]);
    await UI.channels(h, [HOECHST, ["Pan-CK", "#ff2b2b", [300, 4500]]], 1);
    UI.outlines(h);
    UI.imageCardOpen(false);
  },
  hud: hud(P1, 9, [[0.4, 9, "Keep your gates"]], 19.6),
  screenPoses: { PANEL: [600, 420, 1.6] },
  screenCam: [[0, "F"], [0.4, "F"], [1.4, "PANEL"], [18.6, "PANEL"], [19.6, "F"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "j01"], [4.6, "j02"], [8.3, "j03"], [13.4, "j04"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [1.6, { do: "ring", sel: "#gate_slider", dur: 2.2 }],
    // "Save gate version keeps a snapshot you can return to."
    ...PV.tap(4.7, "#gating_more_button", { move: 0.9, ring: false }),
    ...PV.tap(6.1, UI.menuItem("Save gate version"), { move: 0.5 }),
    // "Download Gates exports every gate as a table, and Load Gates reads one back."
    [8.7, { do: "move", to: "#gating_download_icon", dur: 0.8 }],
    [8.9, { do: "ring", sel: "#gating_download_icon", dur: 2.2 }],
    [11.2, { do: "move", to: "#gating_upload_icon", dur: 0.6 }],
    [11.3, { do: "ring", sel: "#gating_upload_icon", dur: 1.9 }],
    // "The eraser clears one marker's gate. Clear all gates starts the image again."
    [13.6, { do: "move", to: "#gate_clear_button", dur: 0.8 }],
    [13.8, { do: "ring", sel: "#gate_clear_button", dur: 1.8 }],
    ...PV.tap(15.4, "#gating_more_button", { move: 0.7, ring: false }),
    [16.6, { do: "move", to: UI.menuItem("Clear all gates"), dur: 0.5 }],
    [16.8, { do: "ring", sel: UI.menuItem("Clear all gates"), dur: 1.6 }],
    [18.6, { do: "key", key: "Escape" }],
  ],
});
