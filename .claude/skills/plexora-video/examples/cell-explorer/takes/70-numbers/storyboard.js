// Chapter 7: columns of numbers. Area -> a colour bar; its high end dragged down; Magma
// from the palette button. Then leiden, whose kind is a guess: Treat as -> Numbers.
// Narration h01-h03.
PV.story({
  duration: 16.5, hd: true,
  async setup(h) {
    await UI.channels(h, [HOECHST], 0);
    document.querySelector(UI.showAll)?.click();
    await UI.mode0("filled");
  },
  hud: hud(LABEL, N, [[0.4, 7, "Numbers"]], 16.5),
  screenPoses: { PANEL: [300, 470, 1.75], WIDE: [790, 545, 1.22] },
  screenCam: [[0, "WIDE"], [0.5, "WIDE"], [1.2, "PANEL"], [16.5, "PANEL"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "h01"], [4.6, "h02"], [9.6, "h03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.9, UI.column, { move: 0.8 }),
    [2.3, { do: "call", fn: () => UI.reveal("Area") }],
    ...PV.tap(2.9, UI.option("Area"), { move: 0.5 }),
    ...drag(4.8, UI.handle(1), [off(UI.handle(1), -50, 0)], { move: 0.8, carry: 0.9 }),
    ...PV.tap(7.0, UI.paletteBtn, { move: 0.7 }),
    ...PV.tap(8.2, UI.palette("Magma"), { move: 0.6 }),
    ...PV.tap(9.8, UI.column, { move: 0.8 }),
    [11.2, { do: "call", fn: () => UI.reveal("leiden") }],
    ...PV.tap(11.7, UI.option("leiden"), { move: 0.5 }),
    [12.9, { do: "ring", sel: UI.override, dur: 2.6 }],
    ...PV.tap(13.4, UI.treatAs("continuous"), { move: 0.7, ring: false }),
    [15.2, { do: "move", to: [1600, 800], dur: 1.0 }],
  ],
});
