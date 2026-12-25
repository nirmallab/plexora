// A scene (scenes.html?part=pairs). Narration f01-f03
PV.story({
  duration: 28.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "f01"], [8.4, "f02"], [17.3, "f03"]],
});
