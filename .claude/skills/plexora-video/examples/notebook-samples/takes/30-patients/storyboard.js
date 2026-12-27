// Every patient once, in two groups, in order. Narration d01 d02. State P1
PV.story({
  duration: 35.1, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 35.1, { at: "bottom-left" }),
  screenPoses: { WIDE: [1152, 560, 1.25], RES: [950, 410, 1.6] },
  screenCam: [[0, "WIDE"], [18.4, "WIDE"], [19.4, "RES"], [35.1, "RES"]],
  voice: [[0.5, "d01"], [11.6, "d02"]],
  captions: [[12.4, 16.4, "dMMR: repair is broken · pMMR: repair works"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MIX), 110)]]),
  cues: [
    drivenBy("the bars", ...view("Cells per mm²")), [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 900], dur: 0.05 }],
    ...tapAt(6.0, UI.side("Per"), { move: 0.8 }), ...tapAt(7.0, UI.opt("Patient"), { move: 0.4, ring: false }), [7.3, { do: "wait", until: () => settled() && /33 patients/.test(step(MIX)().innerText), label: "a bar per patient", max: 120 }],
    [7.6, { do: "move", to: [1500, 940], dur: 0.6 }],
    ...tapAt(12.4, UI.side("Group images by"), { move: 0.7 }), ...tapAt(13.4, UI.opt("MMR"), { move: 0.4, ring: false }), [13.6, { do: "wait", until: () => settled() && !!UI.said(/^dMMR/)(), label: "two groups", max: 120 }],
    ...tapAt(16.7, UI.side("Order by"), { move: 0.7 }), ...tapAt(17.7, UI.opt("CD8 T cell"), { move: 0.4, ring: false }), [17.9, { do: "wait", until: () => settled() && /most CD8 T cell first/.test(step(MIX)().innerText), label: "in order", max: 120 }],
    [18.2, { do: "move", to: [1500, 940], dur: 0.7 }], [19.8, { do: "ring", sel: UI.key(/^CD8 T cell/), dur: 2.0, focus: false }],
    [22.0, { do: "ring", sel: UI.piece("CD8 T cell", "P34"), dur: 4.8, focus: false }],
    [30.9, { do: "move", to: UI.over_("CD8 T cell", "P34"), dur: 1.1 }],
  ],
});
