// A scene (scenes.html?part=time). Narration e01-e03
PV.story({
  duration: 26.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "e01"], [11.8, "e02"], [20.4, "e03"]],
});
