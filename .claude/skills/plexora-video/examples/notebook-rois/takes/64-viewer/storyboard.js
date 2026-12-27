// The same ROIs, in the image viewer. Narration g03. State R
const row = (re) => [...document.querySelectorAll("*")].filter((e) => e.offsetParent && e.children.length === 0 && re.test(e.textContent.trim())).pop();
PV.story({
  duration: 8.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 8.4, { from: -1 }),
  screenPoses: { ALL: [960, 540, 1.0], ROI: [620, 420, 1.45] },
  screenCam: [[0, "ALL"], [1.2, "ALL"], [2.4, "ROI"], [7.4, "ROI"], [8.4, "ALL"]],
  voice: [[0.9, "g03"]],
  cues: [
    [0.03, { do: "wait", until: () => !!row(/^Lumen$/), label: "the ROIs", max: 400 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [620, 700], dur: 0.05 }],
    ...at(2.0, () => row(/^Lumen$/), 0.8, () => !!row(/^Lumen 5$/), "the five"), move(3.0, [950, 290], 0.9), ring(4.6, () => row(/^Lumen$/)?.closest(".tool-card") || row(/^Lumen$/), 2.4),
  ],
});
