// A scene (scenes.html?part=base). Narration e01
PV.story({
  duration: 22.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "e01"]],
});
