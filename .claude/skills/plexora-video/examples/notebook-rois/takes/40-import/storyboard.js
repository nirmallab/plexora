// A colleague's QuPath file, on the image it is of. Narration e01. State V
const ready = drive(...opened, ...drawnAs(() => ROUND, 1.03), ...drawnAs(() => STRIP), ...drawnAs(() => MAGIC, 1.085), ...unpicked, ...settled);
PV.story({
  duration: 17.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 17.0),
  screenPoses: { ALL: [960, 540, 1.0], LIST: [620, 420, 1.5], WIDE: [860, 500, 1.15] },
  screenCam: [[0, "ALL"], [2.0, "ALL"], [3.0, "LIST"], [8.6, "LIST"], [9.6, "WIDE"], [17.0, "WIDE"]],
  voice: [[0.4, "e01"]],
  cues: [
    ...from(ready, 700, 700),
    ...at(4.6, UI.import, 0.9, () => !!UI.drop(), "the import"), ring(5.0, vis(".sm-rg *", /^QuPath and OMERO are currently supported$/), 1.2),
    move(5.4, UI.drop, 0.6), [6.4, { do: "press" }], [6.5, { do: "files", sel: "input[type=file]", paths: ["../../CRC_27b.geojson"] }], [6.6, { do: "wait", until: () => !!UI.btn("Add 5 ROIs")() && !busy(), label: "the file read", max: 200 }],
    ring(7.3, vis(".sm-rg *", /^CRC_27b$/), 1.7), move(7.4, [560, 760], 0.7), ring(9.9, box("file", 790, 385, 1258, 890), 2.4),
    ...at(14.4, UI.btn("Add 5 ROIs"), 0.9, () => /10 ROIs on 2 images/.test(document.body.innerText), "added"), move(15.0, [700, 940], 0.7),
  ],
});
