// Step 4: the command line (scenes/term.html?part=cli; its SCRIPT holds the same times).
// conda env, activate, pip install scimappro (brings plexora), both activations with a
// pasted key, both statuses. Narration e01-e07.
PV.story({
  duration: 40.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  stepCards: [[0, 2.4, "Step 4", "Or use the command line"]],
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  hud: hud(4, 40.0, 2.6),
  captions: [[17.0, 20.6, "pip install plexora: Plexora only"]],
  voice: [[0.3, "e01"], [3.3, "e02"], [10.8, "e03"], [17.0, "e04"], [20.9, "e05"], [25.6, "e06"], [31.2, "e07"]],
  cues: [
    [22.9, { do: "key", key: "Shift", cap: "⌘+V" }],
    [27.9, { do: "key", key: "Shift", cap: "⌘+V" }],
  ],
});
