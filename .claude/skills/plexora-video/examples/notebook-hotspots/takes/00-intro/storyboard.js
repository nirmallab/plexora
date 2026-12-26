// A scene (scenes.html?part=intro). Narration a01-a05
PV.story({
  duration: 55.1, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.1, "a01"], [12.7, "a02"], [20.9, "a03"], [37.9, "a04"], [47.3, "a05"]],
});
