// Chapter 2: arrange. The figure is named (Figure 2); All, Add to page; select all (Cmd+A),
// Layouts -> Top + 3: the overview on top, lettered A-D. Narration e01-e03.
PV.story({
  duration: 17.5, hd: false,
  hud: hud(LABEL, N, [[0.4, 2, "Arrange"]], 17.5),
  screenPoses: { TITLE: [480, 250, 2.0], ASSETS: [420, 420, 1.6], MENU: [960, 360, 1.5] },
  screenCam: [[0, "F"], [0.5, "F"], [1.1, "TITLE"], [4.0, "TITLE"], [4.7, "F"], [5.0, "F"], [5.6, "ASSETS"],
              [8.0, "ASSETS"], [8.7, "F"], [9.4, "F"], [10.0, "MENU"], [12.3, "MENU"], [13.0, "F"], [17.5, "F"]],
  voice: [[0.5, "e01"], [5.0, "e02"], [8.4, "e03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(1.0, UI.title, { move: 1.0 }),
    [2.5, { do: "key", key: "Meta+a" }],
    [2.7, { do: "type", text: "Figure 2", cps: 14 }],
    [3.6, { do: "key", key: "Enter" }],
    ...PV.tap(5.2, UI.binAll, { move: 0.8 }),
    ...PV.tap(6.5, UI.addToPage, { move: 0.6 }),
    [8.0, { do: "move", to: [1400, 640], dur: 0.7 }],
    key(9.0, "Meta+a", "⌘+A"),
    ...PV.tap(9.6, UI.layouts, { move: 0.8 }),
    ...PV.tap(11.0, UI.layout("top3"), { move: 0.6 }),
    [12.6, { do: "move", to: [1400, 700], dur: 1.0 }],
  ],
});
