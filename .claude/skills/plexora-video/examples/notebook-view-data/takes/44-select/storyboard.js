// The corner against the rest of the image. Narration e03 e04. State A
const ready = opened("spatial", { spatial: { color: "Ki67", image: "CRC_29" }, dist: { features: ["Ki67"], kind: "box" } }, () => /Ki67/.test(UI.color()?.textContent || "") && !!UI.map() && !!vis(".sm-dvs button", /^Select cells$/)());
const RING = [[0.985, 0.60], [0.94, 0.75], [0.87, 0.88], [0.83, 0.985], [0.99, 0.985]];
PV.story({
  duration: 25.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 25.2, { from: -1 }),
  screenPoses: { MAP: [768, 600, 1.25], TOP: [570, 360, 1.55], ALL: [845, 450, 1.15] },
  screenCam: [[0, "MAP"], [7.8, "MAP"], [8.7, "TOP"], [12.4, "TOP"], [13.4, "ALL"], [25.2, "ALL"]],
  voice: [[0.4, "e03"], [8.2, "e04"]],
  cues: [
    ...from(ready, 1400, 900),
    ...at(2.9, vis(".sm-dvs button", /^Select cells$/), 0.8), move(3.3, UI.tissue(...RING[0]), 0.6), [4.0, { do: "down" }],
    ...RING.slice(1).map((q, i) => move(4.05 + i * 0.6, UI.tissue(...q), 0.55)), move(6.45, UI.tissue(...RING[0]), 0.5), [7.1, { do: "up" }], [7.2, { do: "wait", until: () => !!vis("*", /^\d+ selected/)(), label: "selected", max: 100 }],
    ...at(9.6, UI.tab("Distributions"), 0.8, drawn("Ki67"), "Distributions"), ...at(11.0, UI.chip("Split by"), 0.7, () => !!UI.opt(/^Selected cells/)(), "the columns"),
    ...at(12.2, UI.opt(/^Selected cells/), 0.6, () => /Other cells/.test(UI.panel("Ki67")()?.textContent || "") && drawn("Ki67")(), "the two"), move(12.8, [960, 860]),
    ring(14.4, UI.group("Ki67", 0, { w: 0.48 }), 1.9), ring(16.6, UI.group("Ki67", 1, { w: 0.48 }), 1.8),
  ],
});
