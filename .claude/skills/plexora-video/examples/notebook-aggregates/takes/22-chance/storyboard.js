// The same, image by image, for lymphocytes. Narration c03. State P2
// off film: Against chance for lymphocytes, in one color, then Samples again
const ready = drive(drawn(), pressed(UI.view("Against chance")), () => !!UI.side("Cell type")(), ...chosen(UI.side("Cell type"), "Lymphocyte"), drawn(/Lymphocytes? in patches/i), () => !!UI.side("Group images by")(), ...chosen(UI.side("Group images by"), "Nothing"), () => true, () => true);
const image = (id, a, b) => () => { const g = UI.plot(AGG)(), f = g._fullLayout, x = f.xaxis._offset + f.xaxis.c2p(a), y = f.yaxis._offset + f.yaxis.c2p(b); return UI.over(g, "pv-im-" + id, x - 15, y - 15, x + 15, y + 15); };   // an image's dot, by its place (percent)
PV.story({
  duration: 20.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 20.2, { from: -1 }),
  screenPoses: { MAP: [950, 425, 1.45] },
  screenCam: [[0, "MAP"], [20.2, "MAP"]],
  voice: [[0.5, "c03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(AGG), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: ready, label: "Against chance", max: 300 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [3.2, { do: "ring", sel: UI.zone("x", 0, 1.0, 1.0, 1.1), dur: 2.0, focus: false }], [5.6, { do: "ring", sel: UI.zone("y", -0.07, 0, 0.0, 1), dur: 1.6, focus: false }],
    [7.4, { do: "ring", sel: image("CRC_34b", 30.0, 57.1), dur: 6.4, focus: false }], [14.2, { do: "ring", sel: image("CRC_35", 14.3, 13.0), dur: 5.2, focus: false }],
  ],
});
