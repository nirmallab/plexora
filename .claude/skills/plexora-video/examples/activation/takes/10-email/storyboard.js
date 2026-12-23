// Step 1: the inbox holds two seat emails from BioCognia, one per product. Open the
// Plexora one, select its key, copy it (keycap). scenes/mail.html. Narration b01-b03.
const row = (m) => `.row[data-msg="${m}"]`;
PV.story({
  duration: 14.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  stepCards: [[0, 2.4, "Step 1", "Copy your licence key"]],
  async setup() { await window.sceneReady; },
  hud: hud(1, 14.6, 2.6),
  screenPoses: { LIST: [500, 260, 1.6], KEY: [1360, 470, 1.75] },
  screenCam: [[0, "F"], [3.0, "F"], [3.7, "LIST"], [8.6, "LIST"], [9.4, "KEY"], [14.6, "KEY"]],
  voice: [[0.3, "b01"], [4.3, "b02"], [9.0, "b03"]],
  cues: [
    [2.6, { do: "cursor", show: true }],
    [4.5, { do: "ring", sel: row("plexora"), dur: 1.9, focus: false }],
    [6.0, { do: "ring", sel: row("scimappro"), dur: 1.4, focus: false }],
    ...PV.tap(7.4, row("plexora"), { move: 0.9 }),
    [10.2, { do: "move", to: () => window.keyBox(), dur: 0.9 }],
    [10.4, { do: "ring", sel: () => window.keyBox(), dur: 3.4 }],
    [11.5, { do: "call", fn: () => window.selectKey() }],
    [12.1, { do: "key", key: "Shift", cap: "⌘+C" }],
  ],
});
