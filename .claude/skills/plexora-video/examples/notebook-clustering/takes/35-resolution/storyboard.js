// Too coarse at 0.6 (cluster 15 is only a T cell); at 1.0 the types come apart. Narration c04-c07. State C06
const names = () => { const c = step(CLUSTER)(); return !!UI.sug(22)() && !!c?.querySelector(".js-plotly-plot .main-svg"); };
const cog = () => step(CLUSTER)().querySelector(".sm-cog");
PV.story({
  duration: 35.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 35.6),
  screenPoses: { TAB: [950, 765, 1.75], SET: [950, 545, 1.75], NEW: [950, 522, 1.75] },
  screenCam: [[0, "TAB"], [10.6, "TAB"], [11.6, "SET"], [18.4, "SET"], [18.5, "NEW"], [35.6, "NEW"]],
  voice: [[0.4, "c04"], [11.2, "c05"], [18.8, "c06"], [28.3, "c07"]],
  tracks: scrollEl(UI.main, [[0, 640], [10.7, 0], [18.2, null], [18.25, 968]], 0.9),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 640], dur: 0.05 }],
    [4.0, { do: "move", to: beside(UI.sugCell(15, 1), 24, 8), dur: 1.0 }],
    [4.9, { do: "ring", sel: UI.sug(15), dur: 5.2, focus: false }],
    [10.2, { do: "move", to: [1505, 460], dur: 0.7 }],
    ...PV.tap(11.7, cog, { move: 0.8 }),
    ...PV.tap(13.7, UI.slider(CLUSTER, 1.0), { move: 0.8, ring: false }),
    ...PV.tap(15.7, vis("button", /^Run as v2$/), { move: 0.9 }),
    [18.1, { do: "wait", until: names, label: "clustering again", max: 300 }],
    [19.2, { do: "ring", sel: UI.sug(4), dur: 3.4, focus: false }], [18.9, { do: "move", to: beside(UI.sugCell(4, 1), 40, 6), dur: 0.8 }],
    [21.4, { do: "ring", sel: UI.sug(19), dur: 2.8, focus: false }], [21.0, { do: "move", to: beside(UI.sugCell(19, 1), 40, 6), dur: 0.8 }],
    [24.2, { do: "ring", sel: UI.sug(14), dur: 3.4, focus: false }], [23.9, { do: "move", to: beside(UI.sugCell(14, 1), 40, 6), dur: 0.8 }],
    [25.2, { do: "ring", sel: UI.sug(15), dur: 2.4, focus: false }],
    [28.8, { do: "move", to: [1010, 470], dur: 1.0 }],
    ...[8, 9, 10].map((n) => [29.0 + (n - 8) * 0.25, { do: "ring", sel: UI.sug(n), dur: 5.4 - (n - 8) * 0.25, focus: false }]),
  ],
});
