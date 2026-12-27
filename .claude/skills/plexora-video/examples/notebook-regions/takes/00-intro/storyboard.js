// A scene (scenes.html?part=intro). Narration a01-a03
PV.story({
  duration: 30.9, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.0, "a01"], [11.6, "a02"], [22.8, "a03"]],
});
