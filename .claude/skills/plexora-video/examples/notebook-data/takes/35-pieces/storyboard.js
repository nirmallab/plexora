// Step 2, Tissue pieces (scimapPieces.js), on a public CODEX tonsil of two pieces: the step shows
// only for an image of several pieces. The map, then the three choices clicked in turn (real:
// saved with the notebook), ending on the default, Pieces of one sample; the fragments line.
// Narration f01-f06.
const S = "main.sm-setup";
const SC = scrollEl(S, [[0, 0], [32.6, 0], [32.8, 2000]], 0.8);
const OPT = (word) => () => [...document.querySelectorAll("main.sm-setup button.sm-qr-cyc-opt")].find((b) => b.textContent.trim().startsWith(word));
const MAPBOX = () => document.querySelector("main.sm-setup .is-pieces canvas, main.sm-setup .is-pieces svg")?.parentElement;
PV.story({
  duration: 37.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 37.0, 0.2),
  tracks(s) { SC(s); },
  async setup() { await openStep("pieces"); },
  screenPoses: { LEAD: [830, 440, 1.4], MAP: [720, 760, 1.6], CARDS: [830, 520, 1.4], LEG: [760, 800, 1.6] },
  screenCam: [[0, "F"], [4.4, "F"], [5.2, "LEAD"], [9.2, "LEAD"], [10.0, "MAP"], [13.6, "MAP"], [14.2, "CARDS"], [32.4, "CARDS"],
              [33.2, "LEG"], [36.4, "LEG"], [37.0, "LEG"]],
  voice: [[0.3, "f01"], [9.4, "f02"], [14.0, "f03"], [20.0, "f04"], [25.6, "f05"], [33.0, "f06"]],
  captions: [[0.5, 4.2, "A CSV table  ·  Tissue pieces"], [4.6, 9.0, "Public CODEX tonsil · 1 image · 40,158 cells"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [1.2, { do: "ring", sel: UI.stepBtn("pieces"), dur: 2.4 }],
    [5.6, { do: "ring", sel: () => document.querySelector("main.sm-setup .is-pieces")?.firstElementChild, dur: 3.0, focus: false }],
    [9.8, { do: "ring", sel: MAPBOX, dur: 3.2, focus: false }],
    ...PV.tap(14.4, OPT("Separate samples"), { move: 1.0 }),
    ...PV.tap(20.4, OPT("Not separate"), { move: 1.0 }),
    ...PV.tap(26.0, OPT("Pieces of one sample"), { move: 1.0 }),
    [28.6, { do: "ring", sel: OPT("Pieces of one sample"), dur: 3.0, focus: false }],
    [33.4, { do: "ring", sel: near("fragments", null, "main.sm-setup .is-pieces"), dur: 2.6 }],
  ],
});
