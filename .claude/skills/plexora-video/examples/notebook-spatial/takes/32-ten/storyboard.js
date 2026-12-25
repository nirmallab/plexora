// Ten is too many: CD4 T cell (1) (2) (3); eight. Narration g03. State N0
const eight = () => { const g = UI.plot(NICHE)(); return !!g?.querySelector(".main-svg") && !UI.nrow("CD4 T cell (3)")() && !!UI.nrow("CD4 T cell")(); };
PV.story({
  duration: 16.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 16.6),
  screenPoses: { RES: [830, 560, 1.18], NAMES: [900, 420, 1.7], COG: [1000, 330, 1.35], FORM: [940, 500, 1.6] },
  screenCam: [[0, "RES"], [0.4, "RES"], [1.6, "NAMES"], [8.2, "NAMES"], [9.3, "COG"], [10.6, "COG"], [11.6, "FORM"], [15.2, "FORM"], [15.3, "RES"], [16.6, "RES"]],
  voice: [[0.4, "g03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NICHE), 110)], [0.6, scrollTo(UI.text(NICHE, /^Each neighborhood across images$/), 180)], [7.65, scrollTo(step(NICHE), 240)], [15.22, scrollTo(step(NICHE), 110)]], [1.0, 0.9, 0.03]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1190, 860], dur: 0.05 }],
    [2.0, { do: "ring", sel: UI.ncell("CD4 T cell (1)", 1), dur: 5.4, focus: false }], [2.8, { do: "ring", sel: UI.ncell("CD4 T cell (2)", 1), dur: 4.6, focus: false }], [3.5, { do: "ring", sel: UI.ncell("CD4 T cell (3)", 1), dur: 3.9, focus: false }],
    ...PV.tap(8.6, within(NICHE, ".sm-cog"), { move: 1.0 }),
    [10.7, { do: "wait", until: () => !!UI.number(NICHE, "Neighborhoods")(), label: "the settings", max: 30 }],
    [11.0, { do: "move", to: UI.number(NICHE, "Neighborhoods"), dur: 0.8 }], [12.0, { do: "click" }], [12.0, { do: "ring", sel: UI.row(NICHE, "Neighborhoods"), dur: 1.6, focus: false }],
    [12.1, { do: "call", fn: setField(UI.number(NICHE, "Neighborhoods")) }], [12.3, { do: "type", text: "8", cps: 6 }],
    ...PV.tap(13.2, within(NICHE, "button", /^Run as v|^Find neighborhoods$/), { move: 0.8 }),
    [15.2, { do: "wait", until: eight, label: "eight neighborhoods", max: 300 }],
  ],
});
