// How many cells are positive for a marker, image by image. Narration c01 c02. State A
const ready = opened("overview", {}, () => !!UI.label("celltypes")());
PV.story({
  duration: 27.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 27.4),
  screenPoses: { TOP: [570, 330, 1.7], PICK: [570, 470, 1.7], ROW: [960, 540, 1.0], KI: [1355, 430, 1.75] },
  screenCam: [[0, "TOP"], [6.2, "TOP"], [7.1, "PICK"], [12.0, "PICK"], [13.0, "ROW"], [15.6, "ROW"], [16.7, "KI"], [27.4, "KI"]],
  voice: [[0.5, "c01"], [15.9, "c02"]],
  cues: [
    ...from(ready),
    ...at(2.6, UI.tab("Abundance"), 0.9, drawn("PD-1"), "Abundance"), move(3.4, [900, 700]),
    ...at(7.2, UI.chip("Show"), 0.7, () => !!UI.opt(/^CD3e$/)(), "the markers"),
    ...at(8.6, UI.opt(/^CD3e$/), 0.5), ...at(9.7, vis(".sm-ui-picker input"), 0.5), [9.9, { do: "type", text: "Ki", cps: 9 }],
    ...at(11.2, UI.opt(/^Ki67$/), 0.5), ...at(12.3, UI.popx, 0.5, drawn("Ki67"), "the plots"), move(12.8, [1240, 780]),
    ring(13.5, UI.group("CD8a", 0), 1.5),
    ring(17.7, UI.group("Ki67", "CRC_29", { w: 0.9 }), 5.0), move(19.2, UI.onBar("Ki67", "CRC_29"), 0.8),
  ],
});
