// The values of Ki67, raw and logged; image by image; the one that stands apart. Narration d01 d02 d03. State A
const ready = opened("abund", { abund: { show: MARKERS }, dist: { features: ["Ki67"] } }, drawn("Ki67"));
const layer = (re) => () => re.test(UI.chip("Layer")()?.textContent || "") && drawn("Ki67")() && !document.querySelector(".sm-dvd-out.is-busy");
PV.story({
  duration: 39.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 39.4),
  screenPoses: { TOP: [570, 330, 1.7], MID: [700, 400, 1.35], KINDS: [1350, 330, 1.7], ALL: [960, 480, 1.0], LEFT: [570, 440, 1.7] },
  screenCam: [[0, "TOP"], [2.8, "TOP"], [3.8, "MID"], [16.6, "MID"], [17.7, "TOP"], [19.8, "TOP"], [20.7, "KINDS"], [22.2, "KINDS"], [23.2, "ALL"], [24.6, "ALL"], [25.6, "KINDS"], [26.9, "KINDS"], [28.0, "LEFT"], [39.4, "LEFT"]],
  voice: [[0.5, "d01"], [18.0, "d02"], [32.9, "d03"]],
  cues: [
    ...from(ready),
    ...at(3.2, UI.tab("Distributions"), 0.8, drawn("Ki67"), "Distributions"), move(4.0, [900, 780]),
    ring(6.4, UI.zone("Ki67", "all", 0, 0, 1, 1), 2.6),
    ...at(10.5, UI.chip("Layer"), 0.8, () => !!UI.opt(/^raw$/)(), "the layers"), ...at(11.6, UI.opt(/^raw$/), 0.5, layer(/raw/), "raw values"), move(12.0, [900, 780], 0.6),
    ...at(14.9, UI.chip("Layer"), 0.6, () => !!UI.opt(/^X · log$/)(), "the layers"), ...at(15.8, UI.opt(/^X · log$/), 0.4, layer(/X/), "logged values"),
    ...at(18.9, UI.chip("Split by"), 0.7, () => !!UI.opt(/^imageid/)(), "the columns"), ...at(20.0, UI.opt(/^imageid/), 0.6, () => /CRC_01/.test(UI.panel("Ki67")()?.textContent || ""), "by image"),
    ...at(21.7, UI.btn("Violin"), 0.7, () => /43 groups/.test(UI.panel("Ki67")()?.textContent || "") && drawn("Ki67")(), "a violin an image"), move(22.4, [1300, 820], 0.6),
    ...at(26.3, UI.btn("By median"), 0.7), move(26.9, [900, 820]),
    ring(28.2, UI.group("Ki67", 0, { w: 0.7 }), 3.4), ring(30.3, UI.zone("Ki67", "mid", 0, 0.5, 1, 0.98), 0.1),
  ],
});
