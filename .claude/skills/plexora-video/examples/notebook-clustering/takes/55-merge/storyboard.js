// The groups checked: Merge names them in one press. Narration f01. State M
const named = () => { const c = step(NAME)(); return !!c?.querySelector(".js-plotly-plot .main-svg"); };
const main = () => document.querySelector(UI.main);
const toResult = () => { main().scrollTop = scrollTo(() => step(NAME)(), 120)(); };
let merge = null;
PV.story({
  duration: 8.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 8.8),
  screenPoses: { CARDS: [950, 560, 1.6], NAMED: [950, 600, 1.35] },
  screenCam: [[0, "CARDS"], [4.18, "CARDS"], [4.2, "NAMED"], [8.8, "NAMED"]],
  voice: [[0.5, "f01"]],
  // the cut goes straight to the drawn result: the wait scrolls there before the frame is filmed
  tracks(s) { if (s < 4.15) main().scrollTop = merge ??= scrollTo(".sm-related-merge", 860)(); else if (named()) toResult(); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 640], dur: 0.05 }],
    ...PV.tap(2.2, ".sm-related-merge", { move: 1.0 }),
    [4.2, { do: "wait", until: () => { if (!named()) return false; toResult(); return true; }, label: "merging", max: 120 }],
    [4.5, { do: "move", to: [1505, 700], dur: 0.8 }],
  ],
});
