// Where the table goes: Tools -> Thresholding opens on the new cells, every marker ready
// to gate. Narration g01.
PV.story({
  duration: 11.0, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST, PANCK, CD45], 0); },
  hud: hud(LABEL, N, [[0.4, 4, "Review"]], 11.0),
  screenPoses: { TOOLS: [420, 200, 1.9] },
  screenCam: [[0, "F"], [0.6, "F"], [1.3, "TOOLS"], [3.6, "TOOLS"], [4.3, "F"], [11.0, "F"]],
  imagePoses: { edge: EDGE },
  imageCam: [[0, "edge"]],
  voice: [[0.5, "g01"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(1.0, UI.toolsMenu, { move: 0.9 }),
    ...PV.tap(2.5, 'a.dropdown-item[data-tool="gating"]', { move: 0.6 }),
    [5.6, { do: "move", to: [300, 560], dur: 1.0 }],
  ],
});
