// A scene (scenes.html?part=p1). Narration a01 a02 a03
PV.story({
  duration: 35.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.2, "a01"], [11.7, "a02"], [26.0, "a03"]],
});
