// Why it matters: clustering the values as they are gives a cluster that is one sample's. Narration b03. State U
const notes = () => [...document.querySelectorAll("summary")].find((e) => e.offsetParent && /^Suggestions and notes/.test(e.textContent.trim()));
const first = () => [...notes().parentElement.querySelectorAll("*")].filter((e) => e.offsetParent && /^7 of 19 clusters come mostly/.test(e.textContent.trim())).pop();
PV.story({
  duration: 12.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 12.4),
  screenPoses: { MAP: [950, 640, 1.4], TAB: [950, 560, 1.72], NOTE: [950, 766, 1.72] },
  screenCam: [[0, "MAP"], [3.6, "MAP"], [4.9, "TAB"], [8.0, "TAB"], [9.0, "NOTE"], [12.4, "NOTE"]],
  voice: [[0.5, "b03"]],
  tracks: scrollEl(UI.main, [[0, 130], [3.5, 743], [7.9, 894]], 1.2),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 560], dur: 0.05 }],
    [5.0, { do: "move", to: beside(UI.sugCell(17, 1), 20, 5), dur: 0.9 }],
    [5.8, { do: "ring", sel: UI.sug(17), dur: 6.0, focus: false }],
    ...PV.tap(7.0, notes, { move: 0.6, ring: false }),
    [9.3, { do: "ring", sel: first, dur: 2.7, focus: false }],
  ],
});
