// The table under the plot: In patients, Most from. Narration e01 e02. State N1
PV.story({
  duration: 29.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 29.2),
  screenPoses: { TAB: [955, 440, 1.45], NUM: [955, 430, 1.6] },
  screenCam: [[0, "TAB"], [6.0, "TAB"], [7.2, "NUM"], [29.2, "NUM"]],
  voice: [[0.5, "e01"], [14.5, "e02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(UI.nhead("Neighborhood"), 235)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1525, 960], dur: 0.05 }],
    [6.9, { do: "ring", sel: UI.span("pv-h", UI.nhead("In patients"), UI.nhead("In patients")), dur: 2.4, focus: false }],
    [9.6, { do: "ring", sel: UI.span("pv-10", UI.ncell("domain_10", "In patients"), UI.ncell("domain_10", "In patients")), dur: 2.4, focus: false }], [9.6, { do: "ring", sel: UI.span("pv-6", UI.ncell("domain_6", "In patients"), UI.ncell("domain_6", "In patients")), dur: 2.4, focus: false }],
    [12.2, { do: "ring", sel: UI.span("pv-3", UI.ncell("domain_3", "In patients"), UI.ncell("domain_3", "In patients")), dur: 2.0, focus: false }],
    [14.8, { do: "ring", sel: UI.span("pv-0", UI.ncell("domain_0", "In patients"), UI.ncell("domain_0", "In patients")), dur: 4.6, focus: false }],
    [19.9, { do: "ring", sel: UI.span("pv-0m", UI.ncell("domain_0", "Most from"), UI.ncell("domain_0", "Most from")), dur: 8.4, focus: false }],
  ],
});
