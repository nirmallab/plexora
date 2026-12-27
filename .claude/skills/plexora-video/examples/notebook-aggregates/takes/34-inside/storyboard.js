// Cell composition split by the patches: who is in the lymphocyte ones. Narration e01. State P7
TOOL = INSIDE;
// the lymphocyte patches' bar (its place among the bars), and the part of it that is one cell type
const LY = /Lymphocyte/;
const place = () => { const a = UI.plot(INSIDE)()._fullLayout.xaxis, k = [a._categories, a.ticktext].map((v) => (v || []).findIndex((x) => LY.test(x))).find((i) => i >= 0); return k ?? 3; };
const part = (type) => () => {     // where plotly drew it: a bar's own bottom and top
  const g = UI.plot(INSIDE)(), k = place(), c = g.calcdata.find((t) => t[0].trace.name === type)?.find((d) => d.p === k);
  return c && UI.data("part-" + type.replace(/ /g, ""), k - 0.46, k + 0.46, c.b, c.s1, INSIDE)();
};
PV.story({
  duration: 24.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 24.4),
  screenPoses: { ALL: [950, 400, 1.45], BARS: [735, 380, 2.25] },
  screenCam: [[0, "ALL"], [6.6, "ALL"], [7.8, "BARS"], [24.4, "BARS"]],
  voice: [[0.5, "e01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INSIDE), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(INSIDE)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [10.1, { do: "ring", sel: () => UI.data("lym", place() - 0.5, place() + 0.5, 0, 100, INSIDE)(), dur: 1.6, focus: false }],
    [11.9, { do: "ring", sel: part("CD4 T cell"), dur: 1.5, focus: false }], [13.6, { do: "ring", sel: part("CD8 T cell"), dur: 1.5, focus: false }],
    [15.3, { do: "ring", sel: part("Treg"), dur: 0.9, focus: false }], [16.2, { do: "ring", sel: part("B cell"), dur: 1.2, focus: false }],
    [17.7, { do: "ring", sel: part("Macrophage"), dur: 4.6, focus: false }],
  ],
});
