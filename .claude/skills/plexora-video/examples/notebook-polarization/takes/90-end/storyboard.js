// A scene (scenes.html?part=end). Narration z01
PV.story({
  duration: 13.0, hd: false, fadeIn: 0.01, fadeOut: 0.8,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.9, "z01"]],
});
