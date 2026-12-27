// Over the tissue: two markers, a box round a gland, its outline; and one that stays out. Narration d01 d04 d02 d03. State V
const ready = drive(...opened, ...drawnAs(() => ROUND, 1.03), ...drawnAs(() => STRIP), ...unpicked, ...settled);
const marker = (name) => vis(".sm-chan-panel .channel-slot", new RegExp("^" + name)), layer = (name) => vis(RG + ".sm-emb-layer", new RegExp("^" + name + "$"));
const chips = () => [...document.querySelectorAll(".sm-rg .sm-chan-x")].filter(shown).length;
const [bx0, by0, bx1, by1] = [Math.min(...MAGIC.map((p) => p[0])) - 9, Math.min(...MAGIC.map((p) => p[1])) - 9, Math.max(...MAGIC.map((p) => p[0])) + 9, Math.max(...MAGIC.map((p) => p[1])) + 9];
PV.story({
  duration: 45.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 45.6, { from: -1 }),
  screenPoses: { TOP: [1280, 360, 1.5], CHAN: [700, 450, 1.5], ALL: [960, 540, 1.0], GLAND: [940, 330, 1.8], OPEN: [940, 620, 2.2] },
  screenCam: [[0, "TOP"], [3.2, "TOP"], [4.0, "ALL"], [5.6, "ALL"], [6.4, "CHAN"], [12.2, "CHAN"], [13.2, "ALL"], [18.8, "ALL"], [19.7, "GLAND"], [31.2, "GLAND"], [32.2, "OPEN"], [45.6, "OPEN"]],
  voice: [[1.0, "d01"], [13.2, "d04"], [17.6, "d02"], [32.7, "d03"]],
  cues: [
    ...from(ready, 1200, 420),
    ...at(3.0, UI.mode("Image overlay"), 0.8, () => !!layer("Cells")() && !busy(), "the image"),
    ...at(5.2, layer("Cells"), 0.9, () => layer("Cells")().className.indexOf("is-on") < 0, "the cells put away"),
    ...at(6.6, last(RG + ".sm-chan-btn"), 0.7, () => !!marker("CD45")(), "the markers"),
    ...at(7.8, marker("CD45"), 0.6), ...at(8.8, vis(".sm-chan-search"), 0.4), [8.9, { do: "type", text: "CK", cps: 12 }],
    ...at(10.0, marker("Pan-CK"), 0.5, () => !marker("Pan-CK")().className.includes("is-disabled"), "both on"), ...at(11.0, last(RG + ".sm-chan-btn"), 0.6, () => chips() === 3, "closed"), ...at(12.0, vis(RG + ".sm-chan-x"), 0.6, () => chips() === 2, "only the two"), move(12.5, [1330, 980], 0.8),
    ...at(19.8, UI.tool("Magic select"), 0.8, () => !!UI.how("Box")(), "Magic select"),
    move(20.6, on([bx0, by0]), 0.8), [21.7, { do: "down" }], move(21.8, on([bx1, by1]), 1.0), [23.0, { do: "up" }], [23.1, { do: "wait", until: () => !!UI.add(), label: "the outline", max: 300 }],
    move(23.6, [1230, 640], 0.7), ring(23.6, UI.count, 1.5), ring(25.4, UI.magic("Extend"), 1.8), ring(27.4, UI.magic("Subtract"), 1.8),
    ...at(30.1, UI.add, 0.8, () => !UI.namer(), "added"), ...at(31.4, UI.done, 0.7), move(31.9, [1330, 900], 0.8),
    ring(33.0, spot("broken", 530, 700, 1065, 1255), 1.8), ring(35.0, spot("side", 900, 840, 1100, 1240), 2.6),
  ],
});
