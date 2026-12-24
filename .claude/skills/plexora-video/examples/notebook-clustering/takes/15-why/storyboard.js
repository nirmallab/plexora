// Why it matters: clustering the values as they are gives a cluster that is one sample's. Narration b03. State U
const notice = () => [...step(CLUSTER)().querySelectorAll("*")].filter((e) => e.offsetParent && /^Clusters follow images/.test(e.textContent.trim())).sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0];
PV.story({
  duration: 12.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 12.4),
  screenPoses: { MAP: [950, 640, 1.4], TAB: [950, 560, 1.72], NOTE: [950, 766, 1.72] },
  screenCam: [[0, "MAP"], [3.6, "MAP"], [4.9, "TAB"], [8.0, "TAB"], [9.0, "NOTE"], [12.4, "NOTE"]],
  voice: [[0.5, "b03"]],
  async setup() { [...step(CLUSTER)().querySelectorAll("button")].find((b) => b.offsetParent && /^Show all/.test(b.textContent.trim()))?.click(); },
  tracks: scrollEl(UI.main, [[0, 130], [3.5, scrollTo(UI.sug(36), 520)], [7.9, scrollTo(notice, 560)]], 1.2),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 560], dur: 0.05 }],
    [5.0, { do: "move", to: beside(UI.sugCell(36, 1), 20, 5), dur: 0.9 }], [8.4, { do: "move", to: [1505, 700], dur: 0.9 }],
    [5.8, { do: "ring", sel: UI.sug(36), dur: 3.0, focus: false }],
    [9.3, { do: "ring", sel: notice, dur: 2.7, focus: false }],
  ],
});
