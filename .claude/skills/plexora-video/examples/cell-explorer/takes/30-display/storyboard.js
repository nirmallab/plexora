// Chapter 3: how cells are drawn. Close in on the stroma; Outlines, Centroids, Filled;
// then the opacity slider down to show the stain, and back. Narration d01-d02.
PV.story({
  duration: 12.0, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST, ["Pan-CK", "#2ee86b", [600, 7000]]], 0); },
  hud: hud(LABEL, N, [[0.4, 3, "Cells on the image"]], 12.0),
  screenPoses: { LOW: [560, 820, 1.45] },
  screenCam: [[0, "F"], [0.6, "F"], [1.4, "LOW"], [11.0, "LOW"], [12.0, "LOW"]],
  imagePoses: { whole: [1033, 1033, 3110], field: [1350, 700, 900] },
  imageCam: [[0, "whole"], [0.3, "whole"], [1.5, "field"]],
  voice: [[0.4, "d01"], [5.0, "d02"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(1.4, UI.mode("outlines"), { move: 0.8 }),
    ...PV.tap(2.7, UI.mode("centroids"), { move: 0.5 }),
    ...PV.tap(3.8, UI.mode("filled"), { move: 0.5 }),
    [5.2, { do: "ring", sel: UI.opacityRow, dur: 3.2 }],
    ...drag(5.3, off(UI.opacity, 42, 0), [off(UI.opacity, -20, 0), off(UI.opacity, -62, 0)], { move: 0.8, carry: 1.4 }),
    ...drag(8.6, off(UI.opacity, -62, 0), [off(UI.opacity, 42, 0)], { move: 0.2, carry: 1.0 }),
  ],
});
