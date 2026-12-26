// A scene (scenes.html?part=intro). Narration a01-a07
PV.story({
  duration: 62.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.1, "a01"], [10.6, "a02"], [19.2, "a03"], [29.6, "a04"], [38.9, "a05"], [49.0, "a06"], [56.9, "a07"]],
});
