// Neighborhood detection, ten of them. Narration g01 g02. State I1, every step folded
const done = () => { const g = UI.plot(NICHE)(); return !!g?.querySelector(".main-svg") && !!UI.nrow("CD4 T cell (3)")(); };
PV.story({
  duration: 17.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 17.4),
  screenPoses: { TOOL: [492, 800, 1.95], FORM: [940, 560, 1.6], RES: [830, 560, 1.18] },
  screenCam: [[0, "TOOL"], [5.4, "TOOL"], [6.6, "FORM"], [16.2, "FORM"], [16.3, "RES"], [17.4, "RES"]],
  voice: [[0.4, "g01"], [10.4, "g02"]],
  tracks: scrollEl(UI.main, [[0, null], [5.6, scrollTo(step(NICHE), 330)], [16.22, scrollTo(step(NICHE), 110)]], [1.0, 0.03]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [900, 700], dur: 0.05 }],
    ...PV.tap(2.4, UI.tool("neighborhoods"), { move: 1.1 }),
    [4.4, { do: "wait", until: () => !!UI.number(NICHE, "Radius")(), label: "step added", max: 30 }],
    [10.2, { do: "ring", sel: UI.row(NICHE, "Neighborhoods"), dur: 2.2, focus: false }],
    [11.5, { do: "move", to: UI.number(NICHE, "Radius"), dur: 0.7 }], [12.4, { do: "click" }], [12.4, { do: "ring", sel: UI.row(NICHE, "Radius"), dur: 1.8, focus: false }],
    [12.6, { do: "call", fn: setField(UI.number(NICHE, "Radius")) }], [12.8, { do: "type", text: "92", cps: 6 }],
    ...PV.tap(14.2, within(NICHE, "button", /^Find neighborhoods$/), { move: 0.8 }),
    [16.2, { do: "wait", until: done, label: "ten neighborhoods", max: 300 }],
  ],
});
