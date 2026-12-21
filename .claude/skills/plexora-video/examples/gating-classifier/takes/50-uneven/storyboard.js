// Part 1, chapter 5: uneven staining. PD-L1 is bright in an immune cluster (A) and
// faint on the tumour edge (B). The gate starts low (6.10); the camera checks both
// places, the gate is raised to 6.40 at B and re-checked at A. Narration f01-f03.
PV.story({
  duration: 21.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["PD-L1", "#ff2b2b", [471, 2400]]], 1);
    await UI.gate(h, "PD-L1", [6.10, full(h, "PD-L1")]);
    UI.outlines(h);
    UI.imageCardOpen(false);
  },
  hud: hud(P1, 9, [[0.4, 5, "Uneven staining"]], 21.4),
  screenPoses: { MID: [760, 560, 1.2] },
  screenCam: [[0, "F"], [7.4, "F"], [8.4, "MID"], [20.4, "MID"]],
  imagePoses: { A: [1500, 990, 560], B: [330, 915, 560] },
  imageCam: [[0, "A"], [3.8, "A"], [6.4, "B", 0.6], [12.4, "B"], [14.6, "A", 0.6], [17.0, "A"], [19.2, "B", 0.6]],
  tracks(s) { slide.track(s); },
  voice: [[0.4, "f01"], [7.8, "f02"], [14.8, "f03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [0.6, { do: "move", to: [1240, 560], dur: 1.0 }],
    // at the faint edge: raise the gate past the haze
    ...slide(9.2, "#gate_slider", "lo", GATES["PD-L1"], { move: 0.9, carry: 2.2 }),
    [12.8, { do: "move", to: [1200, 620], dur: 1.0 }],
  ],
});
