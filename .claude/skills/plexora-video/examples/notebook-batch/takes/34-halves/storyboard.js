// A scene (scenes.html?part=halves). Narration d03
PV.story({
  duration: 24.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "d03"]],
});
