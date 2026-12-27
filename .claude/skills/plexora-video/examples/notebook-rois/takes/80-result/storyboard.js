// Cell composition without the lumens, and the honest limit. Narration h02 h03. State U
const ready = drive(() => !!lastCard()(), inView(), () => true);
const plot = () => [...(lastCard()()?.querySelectorAll(".js-plotly-plot") || [])].find((e) => e.offsetParent);
const run = () => /Done/.test(lastCard()()?.innerText || "") && !!plot()?.querySelector(".main-svg .trace.bars");
// the tallest gray bar: CRC_27's immune cells (46.0%; the next image, CRC_27b, has 40.4%)
const gray = Object.assign(() => {
  const g = plot(), i = g._fullData.findIndex((t) => t.name === "Immune"), r = [...g.querySelectorAll(".trace.bars")][i];
  const q = [...r.querySelectorAll(".point")].map((e) => e.getBoundingClientRect()).sort((a, b) => b.height - a.height)[0];
  return [q.left + q.width / 2, q.top + q.height / 2];
}, { point: true });
PV.story({
  duration: 22.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 22.0, { from: -1 }),
  screenPoses: { ALL: [960, 540, 1.0], RUN: [800, 640, 1.3], PLOT: [900, 620, 1.55] },
  screenCam: [[0, "ALL"], [1.0, "ALL"], [1.8, "RUN"], [2.7, "RUN"], [4.2, "PLOT"], [16.6, "PLOT"], [18.0, "ALL"], [22.0, "ALL"]],
  voice: [[0.3, "h02"], [16.9, "h03"]],
  tracks: glide(3.0, 1.0),
  cues: [
    ...from(ready, 700, 760),
    ...at(1.3, vis(".sm-tool", /^Cell composition/), 0.7, () => !!last("button", /^Compute composition$/)(), "the step"),
    ...at(2.6, last("button", /^Compute composition$/), 0.6, run, "the shares"), move(4.3, gray, 0.8),
    move(16.4, [1500, 1000], 0.9),
  ],
});
