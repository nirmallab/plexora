// Part 1, chapter 8: no genuine positives. Sample_02 (Orion C35) has no B cells.
// Ungated, CD20 outlines every cell; Auto threshold (about 5.50) still finds a split
// and outlines scattered unstained cells; the lower handle goes to the top, so no
// cell is positive. A caption carries the failed-stain point. Narration i01-i04.
PV.story({
  duration: 31.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["CD20", "#ff2b2b", [260, 793]]], 1);
    await UI.gate(h, "CD20");
    UI.outlines(h);
    UI.imageCardOpen(false);
  },
  hud: hud(P1, 9, [[0.4, 8, "No positive cells"]], 31.6),
  screenPoses: { MID: [760, 560, 1.2] },
  screenCam: [[0, "F"], [8.2, "F"], [9.2, "MID"], [30.6, "MID"]],
  imagePoses: { whole: [1028, 1028, 3100], calls: [620, 980, 640] },
  imageCam: [[0, "whole"], [11.6, "whole"], [13.8, "calls"]],
  tracks(s) { slide.track(s); },
  captions: [[24.6, 30.6, "A failed stain is missing data, not a negative result"]],
  voice: [[0.4, "i01"], [4.7, "i02"], [15.6, "i03"], [21.7, "i04"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [1.0, { do: "move", to: [1250, 600], dur: 1.2 }],
    // "Auto threshold still proposes a gate"
    ...PV.tap(8.6, "#gate_auto_button", { move: 0.9 }),
    // "move the gate to the top, so no cell is called positive"
    ...slide(16.4, "#gate_slider", "lo", 99, { move: 0.9, carry: 1.8 }),
    [19.8, { do: "ring", sel: "#gate_slider", dur: 1.8 }],
    [20.4, { do: "move", to: [1200, 640], dur: 1.0 }],
  ],
});
