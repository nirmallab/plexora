// Step 3, the store's setup: opens on Columns (positions and images only); Next, Next, Prepare
// data (real; the wait cue cuts the run). The chooser was answered once (take 40) and is not asked again:
// the notebook opens on the prepared step. Narration i03.
PV.story({
  duration: 9.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 9.0, 0.2),
  async setup() { await openStep("columns"); },
  screenPoses: { MAP: [830, 470, 1.4], STEP: [1050, 300, 1.5] },
  screenCam: [[0, "F"], [0.3, "F"], [0.9, "MAP"], [2.2, "MAP"], [2.8, "F"], [5.8, "F"], [6.4, "STEP"], [9.0, "STEP"]],
  voice: [[0.3, "i03"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [0.8, { do: "ring", sel: UI.map, dur: 1.6, focus: false }],
    ...PV.tap(2.4, UI.next, { move: 0.7 }),
    ...PV.tap(3.6, UI.next, { move: 0.3 }),
    ...PV.tap(4.5, vis("main.sm-setup button.sm-setup-go", /Prepare data/), { move: 0.4 }),
    [5.3, { do: "move", to: [1180, 860], dur: 0.3 }],
    [5.4, { do: "wait", until: () => !document.querySelector("main.sm-setup") && !!UI.dataSettings && !!document.querySelector(UI.dataSettings), label: "Prepare data", max: 180 }],
    [6.6, { do: "ring", sel: () => UI.step("Prepare data")()?.querySelector(".sm-cell-head"), dur: 2.0, focus: false }],
  ],
});
