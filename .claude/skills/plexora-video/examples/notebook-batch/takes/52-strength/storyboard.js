// A scene (scenes.html?part=strength). Narration f02 f03
PV.story({
  duration: 32.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "f02"], [17.2, "f03"]],
});
