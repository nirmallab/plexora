// The zone against chance, patient by patient, then image by image. Narration c01 c02 c03. State P1
// off film: the images of Against chance in one color, then Samples again
const ready = drive(drawn(), pressed(UI.view("Against chance")), drawn(/The zone in each image/), () => !!UI.side("Group images by")(), ...chosen(UI.side("Group images by"), "Nothing"), () => !/by Side/.test(step(PROX)().innerText), pressed(UI.view("Samples")), drawn(/The zone where they all meet/), () => true);
PV.story({
  duration: 39.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 39.8),
  screenPoses: { RES: [950, 400, 1.45], TOP: [950, 370, 1.65], SIDE: [1130, 400, 1.3], MAP: [950, 425, 1.45] },
  screenCam: [[0, "RES"], [2.0, "RES"], [3.0, "TOP"], [21.6, "TOP"], [22.4, "SIDE"], [23.8, "SIDE"], [24.8, "MAP"], [39.8, "MAP"]],
  voice: [[0.5, "c01"], [18.3, "c02"], [22.6, "c03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(PROX), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: ready, label: "Samples", max: 200 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [3.8, { do: "ring", sel: UI.data("zero", -0.05, 0.05, -0.45, 3.45), dur: 1.7, focus: false }],
    [5.8, { do: "ring", sel: UI.line(PROX, "All 3 together"), dur: 2.2, focus: false }], [8.2, { do: "ring", sel: median("All 3 together"), dur: 2.2, focus: false }], [10.6, { do: "ring", sel: median("All 3 together"), dur: 3.2, focus: false }], [14.1, { do: "ring", sel: UI.line(PROX, "All 3 together"), dur: 3.6, focus: false }],
    [18.6, { do: "ring", sel: UI.line(PROX, "CD8 T cell + Treg"), dur: 3.0, focus: false }], [18.8, { do: "ring", sel: UI.line(PROX, "Macrophage + Treg"), dur: 2.8, focus: false }], [19.0, { do: "ring", sel: UI.line(PROX, "CD8 T cell + Macrophage"), dur: 2.6, focus: false }],
    ...PV.tap(21.9, UI.view("Against chance"), { move: 0.6 }), [23.5, { do: "wait", until: drawn(/The zone in each image/), label: "Against chance", max: 90 }], [23.6, { do: "move", to: [1520, 900], dur: 0.6 }],
    [26.4, { do: "ring", sel: UI.zone("x", 0, 1.0, 1.0, 1.1), dur: 2.4, focus: false }], [29.1, { do: "ring", sel: UI.zone("y", -0.07, 0, 0.0, 1), dur: 2.0, focus: false }],
    [31.4, { do: "ring", sel: UI.zone("far", 0.72, 0, 1.0, 0.36), dur: 2.6, focus: false }],
  ],
});
