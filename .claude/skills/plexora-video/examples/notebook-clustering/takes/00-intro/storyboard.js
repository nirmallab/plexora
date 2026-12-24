// A scene (scenes.html?part=p1). Narration a01 a02 a03
PV.story({
  duration: 24.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "a01"], [8.3, "a02"], [17.6, "a03"]],
});
