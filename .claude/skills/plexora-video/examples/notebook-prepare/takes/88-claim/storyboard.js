// A scene (scenes.html?part=claim). Narration h01-h03
PV.story({
  duration: 34.5, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "h01"], [12.4, "h02"], [27.2, "h03"]],
});
