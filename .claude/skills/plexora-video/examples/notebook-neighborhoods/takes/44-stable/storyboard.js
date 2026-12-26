// Check stability, and the edge that sits between. Narration e04. State N1
PV.story({
  duration: 21.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 21.6, { from: -1 }),
  screenPoses: { LOW: [900, 560, 1.6], TAB: [955, 440, 1.45], NUM: [955, 430, 1.6] },
  screenCam: [[0, "LOW"], [3.4, "LOW"], [4.6, "TAB"], [7.6, "TAB"], [8.8, "NUM"], [21.6, "NUM"]],
  voice: [[0.6, "e04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(UI.nhead("Neighborhood"), 235)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1525, 960], dur: 0.05 }],
    ...PV.tap(1.0, within(NICHE, "button", /^Check stability$/), { move: 0.9 }),
    [3.0, { do: "wait", until: () => !!UI.nhead("Stable")(), label: "stability", max: 400 }],
    [3.2, { do: "move", to: [1525, 1000], dur: 0.8 }],
    [4.6, { do: "ring", sel: UI.span("pv-st", UI.nhead("Stable"), UI.nhead("Stable")), dur: 2.8, focus: false }], [7.9, { do: "ring", sel: UI.span("pv-ov", UI.nhead("Overall"), UI.nhead("Overall")), dur: 1.8, focus: false }],
    [10.0, { do: "ring", sel: UI.span("pv-6o", UI.ncell("domain_6", "Overall"), UI.ncell("domain_6", "Overall")), dur: 2.0, focus: false }],
    [12.1, { do: "ring", sel: UI.span("pv-6s", UI.ncell("domain_6", "Stable"), UI.ncell("domain_6", "Stable")), dur: 5.8, focus: false }],
  ],
});
