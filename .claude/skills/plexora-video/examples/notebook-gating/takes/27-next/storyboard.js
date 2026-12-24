// The rest of the panel, quickly, each at its own gate; then N, for the next image (only its keycap: the real press would leave the page). Narration n01. State C
const SETS = [["CD20", [300, 1100]], ["CD8a", [260, 1500]], ["CD31", [260, 1300]], ["Pan-CK", [400, 4500]]];
const turn = ([m, w]) => async (h) => { await UI.channels(h, [NUC, [m, "#ff2b2b", w]], 1); UI.gate(h, m); UI.outlines(h); };
PV.story({
  duration: 5.8, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) { await turn(SETS[1])(h); },
  hud: hud(2, 5.8, { at: "top", from: -1 }),
  screenPoses: { MID: [900, 520, 1.12] },
  screenCam: [[0, "MID"], [5.8, "MID"]],
  imagePoses: { field: [900, 1000, 1900] },
  imageCam: [[0, "field"]],
  voice: [[1.8, "n01"]],
  cues: [
    [0, { do: "cursor", show: false }],
    [1.3, { do: "call", fn: turn(SETS[2]) }], [2.6, { do: "call", fn: turn(SETS[3]) }],
    [4.6, { do: "key", key: "Shift", cap: "N" }],
  ],
});
