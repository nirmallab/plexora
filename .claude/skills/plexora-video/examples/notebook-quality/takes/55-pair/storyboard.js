// A scene (scenes.html?part=pair). Narration e08
PV.story({
  duration: 8.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: { label: "Check quality", from: -0.5, to: 99, total: 7, at: "bottom-left", chapters: [[0, "Folds and artifacts"]], progress: () => 5 },
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "e08"]],
});
