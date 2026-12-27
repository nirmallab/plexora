// Two markers on the same cell; the kinds of plot; saving. Narration c05 c06. State A
const ready = opened("abund", { abund: { show: MARKERS, by: "MMR", compare: true } }, () => drawn("Ki67")() && /Each patient once/.test(document.querySelector(".sm-dva").innerText));
PV.story({
  duration: 22.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 22.6, { from: -1 }),
  screenPoses: { TOP: [670, 350, 1.65], NEW: [570, 430, 1.65], RIGHT: [1355, 350, 1.65] },
  screenCam: [[0, "TOP"], [9.4, "TOP"], [10.3, "NEW"], [12.6, "NEW"], [13.7, "RIGHT"], [22.6, "RIGHT"]],
  voice: [[0.4, "c05"], [13.0, "c06"]],
  cues: [
    ...from(ready),
    ...at(3.6, UI.btn("Combination"), 0.8, () => !!vis(".sm-dva-opt", /^CD8a$/)(), "the builder"),
    ...at(5.0, vis(".sm-dva-opt", /^CD8a$/), 0.6), ...at(5.9, vis('input[aria-label="Add a marker"]'), 0.4), [6.0, { do: "type", text: "PD-1", cps: 14 }],
    ...at(7.4, vis(".sm-dva-opt", /^PD-1$/), 0.5), ring(7.8, vis(".sm-dva-terms"), 1.6),
    ...at(10.0, vis(".sm-dva-b-foot button, .sm-ui-pop button", /^Add to plot$/), 0.7, drawn("CD8a+ PD-1+"), "its panel"),
    ring(10.5, UI.panel("CD8a+ PD-1+"), 1.9), move(10.6, [1250, 700]),
    ...at(15.9, UI.btn("Dot"), 0.6), ...at(16.7, UI.btn("Box"), 0.35), ...at(17.9, UI.btn("Heatmap"), 0.5),
    ...at(19.9, UI.icon("Download"), 0.7, () => !!last("button, [role=menuitem]", /^PDF$/)(), "the files"), move(20.6, last("button, [role=menuitem]", /CSV/), 0.7), [21.8, { do: "key", key: "Escape" }],
  ],
});
