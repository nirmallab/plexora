// A scene (scenes.html?part=intro). Narration a01-a05
PV.story({
  duration: 49.9, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.3, "a01"], [11.9, "a02"], [20.4, "a03"], [28.2, "a04"], [42.6, "a05"]],
});
