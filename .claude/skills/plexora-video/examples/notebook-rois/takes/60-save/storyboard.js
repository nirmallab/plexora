// Review, what overlaps become, and a real save: the ROI column. Narration g01 g02. State V; what it leaves is state R
const back = [pressed(UI.image), () => !!UI.opt(/^CRC_27(?!b)/)(), pressed(UI.opt(/^CRC_27(?!b)/)), () => /CRC_27(?!b)/.test(UI.image()?.textContent || "") && /5 of 5/.test(UI.row("Lumen")()?.textContent || "")];
const ready = drive(...opened, ...drawnAs(() => ROUND, 1.03), ...drawnAs(() => STRIP), ...drawnAs(() => MAGIC, 1.085), ...unpicked, ...imported, ...back, ...settled);
const done = () => !UI.stage() && /Cells labeled by 10 ROIs/.test(lastCard()()?.innerText || "") && /Done/.test(lastCard()().innerText);
const bar = (re) => vis(".sm-cell[data-cell] *", re);
PV.story({
  duration: 26.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 26.0, { from: -1 }),
  screenPoses: { ALL: [900, 560, 1.05], REV: [600, 400, 1.6], FOOT: [640, 720, 1.5], PAGE: [960, 540, 1.0], CARD: [940, 660, 1.5] },
  screenCam: [[0, "ALL"], [2.4, "ALL"], [3.3, "REV"], [12.8, "REV"], [13.7, "FOOT"], [15.3, "FOOT"], [15.9, "PAGE"], [17.0, "PAGE"], [18.0, "CARD"], [26.0, "CARD"]],
  voice: [[0.4, "g01"], [18.2, "g02"]],
  tracks: glide(16.0, 1.1),
  cues: [
    ...from(ready, 700, 860),
    ...at(2.2, UI.btn("Review"), 0.9, () => !!vis('.sm-rg input[value="ROI"], .sm-rg-side input, .sm-rg input')(), "the review"), move(2.7, [560, 640], 0.7),
    ring(3.4, last(".sm-rg input[type=text]"), 1.9), ring(6.0, vis(RG + "*", /^Both names\s*Smallest ROI\s*Category order$/), 2.6),
    ...at(11.6, UI.mode("Smallest ROI"), 0.9), ...at(13.0, UI.mode("Both names"), 0.5),
    ...at(15.0, UI.btn("Save and label cells"), 0.9, done, "the labels"), move(15.6, [1330, 900], 0.8),
    ring(20.0, bar(/^Lumen\s*[\d,]+\s*[\d.]+%$/), 1.2), ring(21.4, bar(/^Outside every ROI/), 1.2), ring(22.8, bar(/^Image with no ROIs/), 2.0),
  ],
});
