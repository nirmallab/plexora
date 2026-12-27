// The file as a map, a block opened, a column found; closed, and opened again. Narration f01 f02. State A
const ready = opened("dist", { dist: { features: ["Ki67"], by: "imageid", kind: "violin", byMedian: true }, abund: { show: ["c1", ...MARKERS], combos: [BOTH], by: "MMR", compare: true } }, drawn("Ki67"));
const block = (name) => vis(".sm-dv-ad button, .sm-dv-ad [role=button], .sm-dv-ad > *", new RegExp("^" + name));
PV.story({
  duration: 22.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 22.4),
  screenPoses: { TOP: [570, 330, 1.7], FIND: [1350, 330, 1.7], WIDE: [1200, 420, 1.35], CLOSE: [1440, 270, 2.0], OPEN: [960, 330, 1.7], KEPT: [738, 415, 1.3] },
  screenCam: [[0, "TOP"], [8.2, "TOP"], [9.2, "FIND"], [11.3, "FIND"], [12.1, "WIDE"], [13.4, "WIDE"], [14.2, "CLOSE"], [15.2, "CLOSE"], [16.1, "OPEN"], [17.0, "OPEN"], [17.9, "KEPT"], [22.4, "KEPT"]],
  voice: [[0.5, "f01"], [13.4, "f02"]],
  cues: [
    ...from(ready),
    ...at(2.0, UI.tab("Data"), 0.8, () => !!vis(".sm-dv-ad")(), "the file"), move(2.8, [700, 640]),
    ring(3.2, vis(".sm-dv-ad"), 1.6), ring(5.0, block("obs"), 1.6), ...at(7.4, block("X"), 0.7), move(8.0, [700, 700], 0.6),
    ...at(9.4, block("obs"), 0.6), ...at(10.8, vis('input[placeholder="Find a column"]'), 0.7), [11.0, { do: "type", text: "cellt", cps: 9 }],
    ...at(15.0, UI.close, 0.7), ...at(16.9, UI.open, 0.8, () => !!vis(".sm-dv-ad")(), "open again"),
    ...at(18.6, UI.tab("Abundance"), 0.7, drawn("Ki67"), "as it was left"), move(19.3, [1240, 960], 0.7),
  ],
});
