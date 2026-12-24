// The summary, the cells kept per image, Apply (real: a Subset step, Passed quality). Narration g01-g05.
const kept = (n) => () => [...document.querySelectorAll(UI.main + " *")].find((e) => new RegExp("^" + n + "[^S]*kept$").test(e.textContent.trim()));
PV.story({
  duration: 29.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 29.6, 0.2),
  async setup() { await openReview("summary"); },
  screenPoses: { TOP: [972, 470, 1.45], IMG: [900, 600, 1.7], BARS: [770, 645, 2.25], NB: [960, 400, 1.45] },
  screenCam: [[0, "F"], [0.4, "F"], [1.3, "TOP"], [4.0, "TOP"], [5.0, "IMG"], [6.4, "IMG"], [9.0, "BARS"], [16.8, "BARS"], [17.6, "TOP"], [21.2, "TOP"], [22.0, "F"], [23.0, "F"], [24.0, "NB"], [29.6, "NB"]],
  voice: [[0.4, "g01"], [4.4, "g02"], [11.6, "g03"], [17.9, "g04"], [24.2, "g05"]],
  tracks: scrollEl(UI.main, [[0, 0], [3.8, scrollTo(UI.section("Cells kept per image"), 420)], [16.8, 0]]),
  cues: [
    [0.2, { do: "cursor", show: true }],
    [1.6, { do: "ring", sel: UI.tile("Cells"), dur: 2.0, focus: false }],
    [4.6, { do: "move", to: [1420, 760], dur: 0.8 }],
    [12.0, { do: "ring", sel: kept("Sample_1"), dur: 4.2, focus: false }],
    [12.5, { do: "ring", sel: kept("Sample_2"), dur: 3.7, focus: false }],
    ...PV.tap(18.4, UI.apply, { move: 1.0 }),
    [20.4, { do: "wait", until: () => !document.querySelector(".sm-qr-main") && /Passed quality/.test(document.body.textContent), label: "Apply", max: 90 }],
    [22.0, { do: "move", to: [1330, 760], dur: 0.8 }],
    ...PV.tap(24.8, UI.review, { move: 1.0, press: true }),
  ],
});
