// Part 1, chapter 3: contrast is not the gate. The contrast slider over the image
// (#gate_contrast_control) is the Pan-CK channel's own window, the same one as the
// Image card's contrast bar (opened here so both move together); dragging it
// brightens and darkens the image while the outlines stay. Narration d01-d03.
PV.story({
  duration: 22.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["Pan-CK", "#ff2b2b", [300, 4500]]], 1);
    await UI.gate(h, "Pan-CK", [GATES["Pan-CK"], full(h, "Pan-CK")]);
    UI.outlines(h);
    UI.imageCardOpen(false);
  },
  hud: hud(P1, 9, [[0.4, 3, "Contrast is not the gate"]], 22.6),
  screenPoses: { CAP: [700, 330, 1.45] },
  screenCam: [[0, "F"], [0.5, "F"], [1.5, "CAP"], [21.6, "CAP"]],
  imagePoses: { edge: [1300, 765, 620] },
  imageCam: [[0, "edge"]],
  tracks(s) { slide.track(s); },
  voice: [[0.4, "d01"], [8.1, "d02"], [17.0, "d03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    // "The slider over the image is the display contrast."
    [1.6, { do: "move", to: "#gate_contrast_control", dur: 1.0 }],
    [1.9, { do: "ring", sel: "#gate_contrast_control", dur: 2.4 }],
    // "the same setting as this channel's slider in the image panel"
    ...PV.tap(4.4, () => UI.imageCard()?.querySelector(".layer-card-header"), { move: 0.9, ring: false }),
    [5.9, { do: "ring", sel: "#channel_contrast", dur: 2.0 }],
    // brighter, then darker: the outlines stay
    ...slide(8.6, "#gate_contrast_control", "hi", 800, { move: 0.8, carry: 1.4 }),
    ...slide(11.4, "#gate_contrast_control", "hi", 7000, { move: 0.4, carry: 1.6 }),
    [14.6, { do: "ring", sel: "#gate_slider", dur: 2.2 }],
    // "Set it so faint staining shows and the background stays dark"
    ...slide(17.2, "#gate_contrast_control", "hi", 3000, { move: 0.7, carry: 1.3 }),
    ...slide(19.4, "#gate_contrast_control", "lo", 320, { move: 0.5, carry: 0.9 }),
  ],
});
