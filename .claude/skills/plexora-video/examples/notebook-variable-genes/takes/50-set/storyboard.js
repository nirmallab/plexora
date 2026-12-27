// The trap: take the cell types out, run again. Narration e01. State K1
PV.story({
  duration: 13.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 13.6),
  screenPoses: { TOP: [950, 340, 1.55], FORM: [950, 420, 1.6] },
  screenCam: [[0, "TOP"], [6.4, "TOP"], [7.2, "FORM"], [13.6, "FORM"]],
  voice: [[0.4, "e01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 140)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 800], dur: 0.05 }],
    ...PV.tap(5.8, UI.gear, { move: 0.8 }), [6.9, { do: "wait", until: () => !!UI.row(GENES, "Within each cell type")(), label: "the settings", max: 60 }],
    ...PV.tap(7.6, () => within(GENES, 'button[role=switch][aria-label="Within each cell type"]')(), { move: 0.7 }), [8.8, { do: "wait", until: () => !!UI.pick("Cell labels")(), label: "the labels", max: 30 }],
    ...PV.tap(9.3, UI.pick("Cell labels"), { move: 0.5 }), ...PV.tap(10.5, vis(".sm-ui-opt", /^cell_type/), { move: 0.5, ring: false }),
    ...PV.tap(12.1, within(GENES, "button", /^Run as v2$/), { move: 0.7 }),
  ],
});
