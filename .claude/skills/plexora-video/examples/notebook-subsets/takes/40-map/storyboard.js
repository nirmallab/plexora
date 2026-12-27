// The group on its image, and a shape drawn round the tumor. Narration e01-e03. State S3 (leaves S4)
const ready = opened("PD-1 positive");
const RING = [[1200, 330], [1300, 225], [1430, 222], [1562, 222], [1562, 480], [1562, 760], [1558, 1012], [1400, 1015], [1260, 1015], [1150, 880], [1170, 770], [1080, 640], [1060, 520], [1100, 440], [1200, 335]];
const chan = (label) => vis(`.sb-map .sm-chan-btn[aria-label="${label}"]`);
PV.story({
  duration: 44.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 44.4),
  screenPoses: { SMALL: [1420, 800, 1.8], ALL: [1100, 570, 1.15], WIDE: [1120, 630, 1.2], CARD: [560, 330, 1.75], TOP: [960, 330, 1.7], FULL: [960, 540, 1.0] },
  screenCam: [[0, "SMALL"], [5.0, "SMALL"], [6.0, "ALL"], [9.0, "ALL"], [10.0, "WIDE"], [28.2, "WIDE"], [29.2, "CARD"], [33.0, "CARD"], [34.0, "FULL"], [37.4, "FULL"], [38.6, "TOP"], [44.4, "TOP"]],
  voice: [[0.5, "e01"], [16.0, "e02"], [28.8, "e03"]],
  cues: [
    ...from(ready, 1350, 640),
    ...at(2.9, UI.image, 0.8, vis(".sm-ui-picker input, .sm-ui-pop input"), "the images"), [3.2, { do: "type", text: "34b", cps: 9 }], ...at(4.5, UI.opt(/^CRC_34b/), 0.5),
    ...at(5.8, UI.mapBtn("Larger"), 0.6), ...at(7.2, UI.mode("Image"), 0.7),
    ...at(9.1, chan("Channels"), 0.7, vis('.sm-chan input[placeholder^="Search"]'), "the channels"), ...at(10.0, vis('.sm-chan input[placeholder^="Search"]'), 0.3), [10.1, { do: "type", text: "Pan", cps: 9 }], ...at(11.1, vis(".sm-chan *", /^Pan-CK$/), 0.5), ...at(12.1, chan("Channels"), 0.5), move(12.5, [1000, 1062], 0.6),
    ring(14.0, vis(".sb-map-status"), 2.0), ...at(17.4, UI.mapBtn("Draw a shape (L)"), 0.8), move(17.8, RING[0], 0.6), [18.6, { do: "down" }],
    ...RING.slice(1).map((q, i) => move(18.65 + i * 0.24, q, 0.24)), [22.2, { do: "up" }],
    ...at(23.6, UI.menu(/^New subset/), 0.6, () => /In use/.test(UI.card(".sb-use")()?.textContent || "") && /of 6,745/.test(UI.mapFoot()?.textContent || ""), "the group"), move(24.0, [1000, 1062], 0.7),
    ring(26.0, vis(".sb-map-status"), 2.4), 
    ...[[29.2, { do: "move", to: UI.name, dur: 0.7 }], [30.1, { do: "click", count: 3 }], [30.4, { do: "type", text: "In the tumor", cps: 11 }], [31.9, { do: "call", fn: () => UI.name().blur() }]],
    move(32.2, [300, 700], 0.7), ring(32.2, vis(".sb-result"), 1.2), ring(34.4, UI.image, 2.0), ring(39.2, vis(".sm-tbtn", /^ROIs$/), 2.6),
  ],
});
