// A scene (scenes.html?part=intro). Narration a01-a07
PV.story({
  duration: 80.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.0, "a01"], [13.6, "a02"], [25.6, "a03"], [30.4, "a04"], [41.6, "a05"], [49.6, "a06"], [62.8, "a07"]],
});
