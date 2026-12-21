// Part 1, chapter 4: a weak marker. CD4 has one hump and a tail; Auto threshold
// (about 5.36) calls nearly every cell. CD3e is added as context from the Image card
// (Add channel, search, green), the gate is raised by hand keeping the dim
// macrophages, a value is typed and nudged, and the context switched off.
// Narration e01-e06. UI: #add_channel_button, .channel-slot rows, #gate_min_value, #gate_nudge_up.
const last = (sel) => () => UI.rows().at(-1)?.querySelector(sel);
PV.story({
  duration: 38.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["CD4", "#ff2b2b", [330, 900]]], 1);
    await UI.gate(h, "CD4");
    UI.outlines(h);
    UI.imageCardOpen(false);
  },
  hud: hud(P1, 9, [[0.4, 4, "A weak marker"]], 38.6),
  screenPoses: { PANEL: [600, 420, 1.6], CARD: [560, 430, 1.45] },
  screenCam: [[0, "F"], [6.6, "F"], [7.6, "PANEL"], [14.2, "PANEL"], [15.0, "CARD"], [23.0, "CARD"], [23.8, "F"], [29.4, "F"], [30.2, "PANEL"], [33.8, "PANEL"], [34.6, "CARD"], [38.6, "CARD"]],
  imagePoses: { whole: [1033, 1033, 3110], cd4: [650, 1215, 600] },
  imageCam: [[0, "whole"], [0.8, "whole"], [3.2, "cd4"]],
  tracks(s) { slide.track(s); },
  voice: [[0.4, "e01"], [6.9, "e02"], [15.1, "e03"], [22.4, "e04"], [29.9, "e05"], [34.4, "e06"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [1.0, { do: "move", to: [1250, 620], dur: 1.2 }],
    // "Its histogram is one hump with a tail."
    [7.8, { do: "ring", sel: "#gate_distribution_plot", dur: 2.6 }],
    // "Auto threshold has no valley to find, and calls nearly every cell positive."
    ...PV.tap(10.4, "#gate_auto_button", { move: 0.8 }),
    // "Add context from the image panel. C D three marks the T cells." (the Image card
    // opens and folds Thresholding; CD3e's window is dimmed as it arrives: on helper T
    // cells it sits on CD4, and the two would sum to white)
    ...PV.tap(15.0, UI.imageHeader, { move: 0.6, ring: false }),
    ...PV.tap(16.2, "#add_channel_button", { move: 0.6 }),
    ...PV.tap(17.4, last(".marker-combobox-input"), { move: 0.4, ring: false }),
    [18.3, { do: "type", text: "CD3", cps: 12 }],
    ...PV.tap(18.9, UI.option("CD3e"), { move: 0.4, ring: false }),
    [19.7, { do: "call", fn: (h) => UI.window(h, "CD3e", [700, 4500]) }],
    // each tap clicks after its move and a pause: the swatch clicks at ~20.6, its popover
    // opens on the next frame, and Green is clicked after that
    ...PV.tap(19.9, () => UI.row("CD3e")?.querySelector(".channel-color-swatch"), { move: 0.4, ring: false }),
    ...PV.tap(21.0, () => document.querySelector('.color-swatch-popover.is-open .color-swatch-option[title="Green"]'), { move: 0.4, ring: false }),
    // back to Thresholding
    ...PV.tap(22.0, UI.gateHeader, { move: 0.6, ring: false }),
    // "Raise the gate until the unstained cells drop out, but keep the dim macrophages."
    ...slide(23.8, "#gate_slider", "lo", GATES.CD4, { move: 0.8, carry: 2.6 }),
    [27.8, { do: "move", to: [1150, 600], dur: 1.0 }],
    // "You can also type a value, or nudge the gate one step with the arrows."
    ...PV.tap(29.9, "#gate_min_value", { move: 0.8, ring: false }),
    [31.1, { do: "key", key: "Meta+A" }],
    [31.3, { do: "type", text: "5.79", cps: 10 }],
    [31.9, { do: "key", key: "Enter" }],
    ...PV.tap(32.3, "#gate_nudge_up", { move: 0.5 }),
    // "When you are done, switch the context marker off again."
    ...PV.tap(34.4, UI.imageHeader, { move: 0.6, ring: false }),
    ...PV.tap(35.5, () => UI.row("CD3e")?.querySelector(".channel-slot-eye"), { move: 0.6 }),
  ],
});
