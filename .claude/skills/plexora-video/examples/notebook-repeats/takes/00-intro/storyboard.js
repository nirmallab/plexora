// A scene (scenes.html?part=intro). Narration a01-a04
PV.story({
  duration: 49.3, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.0, "a01"], [11.3, "a02"], [28.6, "a03"], [39.8, "a04"]],
});
