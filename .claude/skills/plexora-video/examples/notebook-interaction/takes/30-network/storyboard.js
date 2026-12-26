// The network: lines, Edges, and where the dots sit. Narration d01 d02. State J1
PV.story({
  duration: 27.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 27.0),
  screenPoses: { ALL: [1130, 420, 1.3], NET: [900, 470, 1.6], GROUP: [850, 560, 2.2], EDGE: [800, 420, 1.75] },
  screenCam: [[0, "ALL"], [2.4, "ALL"], [3.5, "NET"], [8.4, "NET"], [9.6, "GROUP"], [13.0, "GROUP"], [14.2, "EDGE"], [20.4, "EDGE"], [21.5, "NET"], [27.0, "NET"]],
  voice: [[0.5, "d01"], [13.3, "d02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 640], dur: 0.05 }],
    ...PV.tap(0.4, UI.view("Network"), { move: 0.9 }),
    [2.2, { do: "wait", until: drawn(/Pairs that are neighbors/), label: "the network", max: 60 }],
    [2.6, { do: "move", to: [1240, 860], dur: 0.9 }],
    ...PV.tap(13.6, within(INTER, "button", /^Edges/), { move: 1.0 }), ...PV.tap(17.4, UI.menu(/^Both/), { move: 0.8, ring: false }),
    [19.6, { do: "move", to: [1240, 860], dur: 0.9 }],
  ],
});
