// A scene (scenes.html?part=steady). Narration e05
PV.story({
  duration: 22.7, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "e05"]],
});
