// A scene (scenes.html?part=claim). Narration h02 h03
PV.story({
  duration: 30.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "h02"], [13.3, "h03"]],
});
