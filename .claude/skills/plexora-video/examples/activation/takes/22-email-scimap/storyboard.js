// SCIMAP Pro's own email: open it, select its key, copy. Narration c07.
const row = (m) => `.row[data-msg="${m}"]`;
PV.story({
  duration: 6.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  hud: hud(2, 6.2, 0),
  screenPoses: { LIST: [500, 260, 1.6], KEY: [1360, 470, 1.75] },
  screenCam: [[0, "LIST"], [1.9, "LIST"], [2.6, "KEY"], [6.2, "KEY"]],
  voice: [[0.3, "c07"]],
  cues: [
    [0.1, { do: "cursor", show: true }],
    ...PV.tap(0.4, row("scimappro"), { move: 0.8 }),
    [2.4, { do: "move", to: () => window.keyBox(), dur: 0.8 }],
    [2.6, { do: "ring", sel: () => window.keyBox(), dur: 3.0 }],
    [3.8, { do: "call", fn: () => window.selectKey() }],
    [4.4, { do: "key", key: "Shift", cap: "⌘+C" }],
  ],
});
