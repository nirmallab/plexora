// A scene (scenes.html?part=intro). Narration a01-a05
PV.story({
  duration: 63.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.0, "a01"], [17.25, "a02"], [25.6, "a03"], [36.55, "a04"], [52.6, "a05"]],
});
