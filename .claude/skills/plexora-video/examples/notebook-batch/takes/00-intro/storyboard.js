// A scene (scenes.html?part=intro). Narration a01 a02 a03 a04 a05
PV.story({
  duration: 62.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.0, "a01"], [17.6, "a02"], [34.8, "a03"], [44.0, "a04"], [56.0, "a05"]],
});
