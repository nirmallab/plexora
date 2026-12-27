// A scene (scenes.html?part=intro). Narration a01 a02 a03 a04 a05
PV.story({
  duration: 81.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.0, "a01"], [18.9, "a02"], [30.9, "a03"], [43.5, "a04"], [60.6, "a05"]],
});
