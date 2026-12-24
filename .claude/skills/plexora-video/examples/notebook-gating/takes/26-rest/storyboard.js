// The rest of the panel, quickly, each at its own gate; then Done. Narration c09. State C
const SETS = [["CD8a", [400, 6000]], ["FOXP3", [350, 2600]], ["SOX10", [500, 5000]], ["CD31", [250, 2600]]];
const turn = ([m, w]) => async (h) => { await UI.channels(h, [NUC, [m, "#ff2b2b", w]], 1); UI.gate(h, m); UI.outlines(h); };
PV.story({
  duration: 7.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) { await turn(SETS[0])(h); },
  hud: hud(2, 7.4, { at: "top", from: -1 }),
  screenPoses: { MID: [900, 520, 1.12], CARD: [1140, 860, 1.7] },
  screenCam: [[0, "MID"], [3.8, "MID"], [4.7, "CARD"], [7.4, "CARD"]],
  imagePoses: { field: [33150, 8395, 2400] },
  imageCam: [[0, "field"]],
  voice: [[0.4, "c09"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [1.1, { do: "call", fn: turn(SETS[1]) }], [2.1, { do: "call", fn: turn(SETS[2]) }], [3.1, { do: "call", fn: turn(SETS[3]) }],
    ...PV.tap(4.0, UI.back, { move: 1.0, press: true }),
  ],
});
