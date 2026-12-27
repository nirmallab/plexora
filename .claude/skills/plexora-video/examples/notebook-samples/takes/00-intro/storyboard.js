// A scene (scenes.html?part=intro). Narration a01 a02 a03
PV.story({
  duration: 44.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.0, "a01"], [18.0, "a02"], [28.9, "a03"]],
});
