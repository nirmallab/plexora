// A scene (scenes.html?part=settings). Narration f01-f03
PV.story({
  duration: 38.9, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "f01"], [14.45, "f02"], [27.75, "f03"]],
});
