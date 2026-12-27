// A scene (scenes.html?part=intro). Narration a01-a07
PV.story({
  duration: 77.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.0, "a01"], [13.2, "a02"], [23.0, "a03"], [28.6, "a04"], [40.8, "a05"], [52.2, "a06"], [68.0, "a07"]],
});
