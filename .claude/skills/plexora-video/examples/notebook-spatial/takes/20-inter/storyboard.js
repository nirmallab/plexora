// Cell-cell interaction within 30 um, run. Narration f01 f02. State D1, every step folded
const done = () => { const g = UI.plot(INTER)(); return !!g?.querySelector(".main-svg") && !!within(INTER, "button", /^Rerun$/)(); };
PV.story({
  duration: 21.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 21.0),
  screenPoses: { TOOL: [565, 750, 1.7], FORM: [940, 560, 1.6], RES: [830, 480, 1.35] },
  screenCam: [[0, "TOOL"], [3.8, "TOOL"], [4.9, "FORM"], [19.2, "FORM"], [19.3, "RES"], [21.0, "RES"]],
  voice: [[0.4, "f01"], [4.7, "f02"]],
  tracks: scrollEl(UI.main, [[0, null], [3.9, scrollTo(step(INTER), 330)], [19.22, scrollTo(step(INTER), 110)]], [1.0, 0.03]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [900, 700], dur: 0.05 }],
    ...PV.tap(1.6, UI.tool("interaction"), { move: 1.1 }),
    [3.6, { do: "wait", until: () => !!UI.number(INTER, "Radius")(), label: "step added", max: 30 }],
    [5.6, { do: "ring", sel: UI.row(INTER, "Radius"), dur: 9.4, focus: false }],
    [10.0, { do: "move", to: UI.number(INTER, "Radius"), dur: 0.9 }], [11.2, { do: "click" }],
    [11.4, { do: "call", fn: setField(UI.number(INTER, "Radius")) }], [11.7, { do: "type", text: "92", cps: 6 }],
    [12.6, { do: "move", to: [1180, 690], dur: 0.8 }],
    ...PV.tap(16.8, within(INTER, "button", /^Run cell/), { move: 0.9 }),
    [19.2, { do: "wait", until: done, label: "interaction", max: 300 }],
  ],
});
