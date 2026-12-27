// The list: each image's, a search, a source, and an ROI left out. Narration f01. State V
const ready = drive(...opened, ...drawnAs(() => ROUND, 1.03), ...drawnAs(() => STRIP), ...drawnAs(() => MAGIC, 1.085), ...unpicked, ...imported, ...settled);
PV.story({
  duration: 20.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 20.4),
  screenPoses: { ALL: [900, 500, 1.1], LIST: [640, 400, 1.5] },
  screenCam: [[0, "ALL"], [2.6, "ALL"], [3.6, "LIST"], [20.4, "LIST"]],
  voice: [[0.4, "f01"]],
  cues: [
    ...from(ready, 700, 700), ring(1.0, UI.row("Lumen"), 1.8),
    ...at(4.4, UI.image, 0.8, () => !!UI.opt(/^CRC_27(?!b)/)(), "the images"), ...at(5.6, UI.opt(/^CRC_27(?!b)/), 0.6, () => /CRC_27(?!b)/.test(UI.image()?.textContent || "") && /5 of 5/.test(UI.row("Lumen")()?.textContent || ""), "CRC_27"),
    ...at(6.8, UI.fold, 0.6), ...at(7.9, UI.search, 0.5), [8.1, { do: "type", text: "3", cps: 10 }], [9.3, { do: "key", key: "Backspace" }],
    ...at(10.3, UI.source, 0.5, () => !!UI.opt(/^Drawn here/)(), "the sources"), ...at(11.3, UI.opt(/^Drawn here/), 0.5), ...at(12.6, UI.source, 0.5, () => !!UI.opt(/^All sources/)(), "the sources"), ...at(13.4, UI.opt(/^All sources/), 0.4),
    ...at(14.6, UI.check("Lumen 2"), 0.7, () => /4 of 5/.test(UI.row("Lumen")().textContent), "left out"), move(15.1, [560, 560], 0.6), ring(15.4, UI.row("Lumen 2"), 2.4), ...at(18.8, UI.check("Lumen 2"), 0.6), move(19.2, [560, 600], 0.6),
  ],
});
