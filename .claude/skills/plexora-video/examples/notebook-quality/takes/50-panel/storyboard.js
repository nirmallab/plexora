// A scene (scenes.html?part=panel). Narration e01 e02 e03
PV.story({
  duration: 26.7, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: { label: "Check quality", from: -0.5, to: 99, total: 7, at: "bottom-left", chapters: [[0, "Folds and artifacts"]], progress: () => 5 },
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "e01"], [10.8, "e02"], [18.7, "e03"]],
});
