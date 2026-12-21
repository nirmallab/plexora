// Part 1, chapter 6: background. CD163 has a haze over the stroma; Auto threshold
// (about 5.10) lands inside it and outlines most cells; the gate is raised above
// the background to 5.78. Narration g01-g03.
PV.story({
  duration: 19.0, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["CD163", "#ff2b2b", [289, 800]]], 1);
    await UI.gate(h, "CD163");
    UI.outlines(h);
    UI.imageCardOpen(false);
  },
  hud: hud(P1, 9, [[0.4, 6, "Background"]], 19.0),
  screenPoses: { MID: [760, 560, 1.2] },
  screenCam: [[0, "F"], [5.6, "F"], [6.6, "MID"], [18.0, "MID"]],
  imagePoses: { whole: [1033, 1033, 3110], haze: [350, 1490, 620] },
  imageCam: [[0, "whole"], [0.8, "whole"], [3.2, "haze"]],
  tracks(s) { slide.track(s); },
  voice: [[0.4, "g01"], [5.9, "g02"], [11.1, "g03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [1.0, { do: "move", to: [1200, 640], dur: 1.2 }],
    // "Auto threshold puts the gate inside that haze"
    ...PV.tap(6.6, "#gate_auto_button", { move: 0.9 }),
    // "Raise the gate above the background."
    ...slide(11.6, "#gate_slider", "lo", GATES.CD163, { move: 0.9, carry: 2.6 }),
    [15.6, { do: "move", to: [1180, 620], dur: 1.0 }],
  ],
});
