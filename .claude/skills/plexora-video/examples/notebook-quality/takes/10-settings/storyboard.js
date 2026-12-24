// The step: Check quality added from the tool list, and its radius. Narration b01-b02.
PV.story({
  duration: 14.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 14.6, 0.6),
  screenPoses: { LIST: [560, 380, 1.5], CARD: [960, 480, 1.4], RAD: [900, 560, 2.0] },
  screenCam: [[0, "F"], [1.2, "F"], [2.2, "LIST"], [4.8, "LIST"], [5.9, "CARD"], [8.2, "CARD"], [9.3, "RAD"], [14.6, "RAD"]],
  voice: [[0.5, "b01"], [8.6, "b02"]],
  cues: [
    [0.3, { do: "cursor", show: true }],
    ...PV.tap(2.4, UI.tool, { move: 1.0 }),
    [4.0, { do: "wait", until: () => !!document.querySelector(UI.radius), label: "step added", max: 30 }],
    [8.8, { do: "move", to: UI.radius, dur: 1.2 }],
    [9.4, { do: "ring", sel: UI.field("radius"), dur: 4.6, focus: false }],
  ],
});
