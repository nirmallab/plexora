// A scene (scenes.html?part=intro). Narration a01-a03
PV.story({
  duration: 36.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[2.6, "a01"], [16.9, "a02"], [23.4, "a03"]],
});
