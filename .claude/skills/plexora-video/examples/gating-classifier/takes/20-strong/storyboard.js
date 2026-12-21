// Part 1, chapter 2: a strong marker. Pan-CK picked from the Marker box (search),
// its histogram read, Auto threshold (the GMM gate, 5.61 on C34), the gland edge
// checked on the tissue with T, then the gate raised by hand past the cells that
// only catch their neighbours' signal. Narration c01-c07.
// UI: #gate_marker_select, #gate_distribution_plot, #gate_auto_button, #gate_slider.
const plot = (fx, fy) => () => {
  const r = document.querySelector("#gate_distribution_plot")?.getBoundingClientRect();
  return r ? [r.left + r.width * fx, r.top + r.height * fy] : null;
};
PV.story({
  duration: 38.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["Pan-CK", "#ff2b2b", [300, 4500]]], 1);
    UI.outlines(h);
  },
  hud: hud(P1, 9, [[0.4, 2, "A strong marker"]], 38.6),
  screenPoses: { PANEL: [600, 420, 1.6], HIST: [330, 430, 2.2], MID: [760, 560, 1.2] },
  screenCam: [[0, "F"], [0.6, "F"], [1.6, "PANEL"], [5.3, "PANEL"], [6.3, "HIST"], [17.6, "HIST"], [18.6, "F"],
              [26.8, "F"], [27.8, "MID"], [36.6, "MID"]],
  imagePoses: { whole: [1033, 1033, 3110], edge: [1300, 765, 620] },
  imageCam: [[0, "whole"], [18.4, "whole"], [20.6, "edge"]],
  tracks(s) { slide.track(s); },
  voice: [[0.4, "c01"], [5.3, "c02"], [12.3, "c03"], [17.9, "c04"], [22.9, "c05"], [26.8, "c06"], [35.2, "c07"]],
  cues: [
    [0, { do: "cursor", show: true }],
    // "Pan C K stains the tumour epithelium."
    ...PV.tap(0.8, UI.markerInput, { move: 0.9, ring: false }),
    [2.1, { do: "type", text: "Pan", cps: 12 }],
    ...PV.tap(2.6, UI.option("Pan-CK"), { move: 0.5, ring: false }),
    // the histogram: the unstained cells, then the long tail
    [5.6, { do: "ring", sel: "#gate_distribution_plot", dur: 6.0 }],
    [6.8, { do: "move", to: plot(0.17, 0.3), dur: 0.9 }],
    [9.2, { do: "move", to: plot(0.62, 0.75), dur: 1.1 }],
    // "Auto threshold fits the two groups and puts the gate between them."
    ...PV.tap(12.8, "#gate_auto_button", { move: 0.9 }),
    [15.6, { do: "ring", sel: "#gate_slider", dur: 1.8 }],
    // "Zoom in, and check them against the stain."
    [18.6, { do: "move", to: [1200, 600], dur: 1.2 }],
    // "Press T to hide the outlines"
    [23.9, { do: "key", key: "t" }],
    [25.9, { do: "key", key: "t" }],
    // "Raise the gate until the outlines sit on stained cells."
    ...slide(29.2, "#gate_slider", "lo", GATES["Pan-CK"], { move: 0.9, carry: 2.6 }),
    // "The gate is saved as soon as you let go."
    [35.4, { do: "ring", sel: "#gate_slider", dur: 2.0 }],
    [35.8, { do: "move", to: [1180, 640], dur: 1.0 }],
  ],
});
