// The other plots, each for what it is good for. Narration d03. State P1
const shown = (name, t, re) => [...tapAt(t, UI.view(name), { move: 0.6 }), [t + 0.2, { do: "wait", until: () => (re ? re.test(step(MIX)().innerText) && !/Drawing/.test(step(MIX)().innerText) : settled()), label: name, max: 240 }]];
PV.story({
  duration: 24.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 24.2, { from: -1, at: "bottom-left" }),
  screenPoses: { WIDE: [1152, 540, 1.25] },
  screenCam: [[0, "WIDE"], [24.2, "WIDE"]],
  voice: [[0.5, "d03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MIX), 110)]]),
  cues: [
    drivenBy("the bars", ...view("Counts"), ...view("Pies"), ...view("Similarity"), ...view("By sample column"), ...view("Where each is"), ...view("Cells per mm²")), [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1540, 700], dur: 0.05 }],
    ...shown("Counts", 2.6, /Cells of each kind per image/), ...shown("Where each is", 7.4, /Where each kind of cell is/), ...shown("By sample column", 10.9, /per image, by Side/), ...shown("Similarity", 14.2, /correlat|alike/i), ...shown("Pies", 16.9, /Share of cells per image/), ...shown("Per mm² table", 21.3, /Tissue mm²/),
  ],
});
