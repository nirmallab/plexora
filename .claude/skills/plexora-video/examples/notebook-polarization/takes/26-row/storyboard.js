// Back to the row: one color all the way across. c05 is still speaking. State K0, the row chosen off film
const ready = drive(() => !!UI.view("By cell type")(), pressed(UI.view("By cell type")), drawn(/in each cell type/), ...chosen(UI.side("Marker"), "Pan-CK"), drawn(/Pan-CK pointing/), () => true);
PV.story({
  duration: 6.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 6.6, { from: -1 }),
  screenPoses: { ROW: [800, 400, 1.75] },
  screenCam: [[0, "ROW"], [6.6, "ROW"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(POLAR), 110)]]),
  cues: [[0.02, { do: "wait", until: ready, label: "the row", max: 240 }], [0.1, { do: "cursor", show: false }],
    [0.3, { do: "ring", sel: UI.line(POLAR, "Epithelial", 1.001), dur: 2.8, focus: false }], [3.5, { do: "ring", sel: UI.box(POLAR, "all", "CD45"), dur: 2.4, focus: false }]],
});
