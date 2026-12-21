// Part 2, chapter 4: train again (play), read the new calls in the field, the Marker
// list's filled dot (the classifier decides CD68), Download Cells (calls, scores,
// examples), the eraser pointed at. Starts from 130's labels. Narration o01-o05.
// UI: #clf_train_button, #clf_summary, #clf_download_button, #clf_revert_button.
const opt = (v) => () => [...document.querySelectorAll(`.marker-combobox-option[data-value="${v}"]`)].find((e) => e.offsetParent !== null);
let before = "";
PV.story({
  duration: 30.0, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["CD68", "#ff2b2b", [454, 1500]]], 1);
    h.ctrl.setGateMarker("CD68", { force: true });
    UI.outlines(h);
    UI.imageCardOpen(false);
    before = document.querySelector("#clf_summary")?.textContent || "";
  },
  hud: hud(P2, 4, [[0.4, 4, "Train again and keep"]], 30.0),
  screenPoses: { PANEL: [600, 420, 1.6] },
  screenCam: [[0, "F"], [0.3, "F"], [1.2, "PANEL"], [3.4, "PANEL"], [4.2, "F"], [11.0, "F"], [11.8, "PANEL"], [29.0, "PANEL"]],
  imagePoses: { field: CLF.FIELD },
  imageCam: [[0, "field"]],
  voice: [[0.4, "o01"], [3.6, "o02"], [11.6, "o03"], [17.6, "o04"], [24.7, "o05"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.5, "#clf_train_button", { move: 0.8 }),
    [1.7, { do: "wait", until: () => (document.querySelector("#clf_summary")?.textContent || "") !== before
             && !/…/.test(document.querySelector("#clf_status")?.textContent || ""), label: "Training", max: 120 }],
    [1.9, { do: "ring", sel: "#clf_summary", dur: 2.0 }],
    [4.4, { do: "move", to: [1250, 620], dur: 1.0 }],
    // "A filled dot in the marker list means the classifier ... decides this marker."
    ...PV.tap(12.0, UI.markerInput, { move: 0.9, ring: false }),
    [13.4, { do: "move", to: opt("CD68"), dur: 0.6 }],
    [13.6, { do: "ring", sel: opt("CD68"), dur: 2.6 }],
    ...PV.tap(16.4, opt("CD68"), { move: 0.2, ring: false }),
    // "Download Cells exports the calls and scores ... and your training examples"
    ...PV.tap(17.9, "#clf_download_button", { move: 0.8 }),
    [19.6, { do: "ring", sel: () => document.querySelector(".plx-menu:not([hidden])") || null, dur: 3.6 }],
    [23.6, { do: "key", key: "Escape" }],
    // "The eraser gives the marker back to its threshold, and keeps your examples."
    [25.0, { do: "move", to: "#clf_revert_button", dur: 0.9 }],
    [25.2, { do: "ring", sel: "#clf_revert_button", dur: 2.6 }],
  ],
});
