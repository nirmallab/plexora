// Go and look: CRC_29 by cell type, by Ki67, and over its image. Narration e01 e02. State A
const ready = opened("dist", { dist: { features: ["Ki67"], by: "imageid", kind: "violin", byMedian: true }, spatial: { color: "celltypes" } }, drawn("Ki67"));
const lit = (re) => () => re.test(UI.color()?.textContent || "") && !document.querySelector(".sm-dvs .sm-spin");
PV.story({
  duration: 27.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 27.4),
  screenPoses: { TOP: [570, 330, 1.7], ALL: [960, 540, 1.0], SIDE: [1258, 430, 1.45], MAP: [900, 580, 1.25], CORNER: [1030, 700, 1.5] },
  screenCam: [[0, "TOP"], [1.6, "TOP"], [2.6, "SIDE"], [10.6, "SIDE"], [11.6, "TOP"], [13.4, "TOP"], [14.4, "MAP"], [15.6, "MAP"], [16.5, "CORNER"], [18.0, "CORNER"], [19.0, "MAP"], [27.4, "MAP"]],
  voice: [[0.4, "e01"], [11.2, "e02"]],
  cues: [
    ...from(ready),
    ...at(1.5, UI.tab("Spatial"), 0.7, () => !!UI.legend("Epithelial")(), "the map"),
    ...at(2.7, UI.side("Images"), 0.7),
    ...at(3.6, vis('.sm-dvs input[placeholder="Search images"]'), 0.5), [3.75, { do: "type", text: "29", cps: 12 }],
    ...at(5.0, vis(".sm-dvs .sm-nav-row", /^CRC_29/), 0.5, () => /CRC_29/.test(document.querySelector(".sm-dvs .sm-emb-legend-sel")?.textContent || ""), "CRC_29"), ...at(6.2, UI.side("celltypes"), 0.7),
    ring(7.0, vis(".sm-dvs .sm-emb-legend-sel"), 2.0), ring(9.0, UI.legend("Epithelial"), 2.0),
    ...at(12.2, UI.color, 0.7, () => !!vis('.sm-pick-pop input, input[type=search], .sm-pick-menu input')(), "the list"), [12.4, { do: "type", text: "Ki67", cps: 12 }], [13.0, { do: "key", key: "Enter" }], [13.1, { do: "wait", until: lit(/Ki67/), label: "Ki67", max: 200 }], move(13.3, [1440, 760], 0.7),
    ring(16.0, UI.spotbox("corner", 0.83, 0.62, 1.0, 1.0), 2.6),
    ...at(18.7, UI.mode("Image overlay"), 0.8, imageUp, "the image"), move(19.5, [1440, 860], 0.8), ring(21.2, UI.spotbox("corner2", 0.83, 0.62, 1.0, 1.0), 1.8),
  ],
});
