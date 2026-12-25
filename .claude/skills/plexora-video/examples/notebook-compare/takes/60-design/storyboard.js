// A scene (scenes.html?part=design). Narration h01-h03
PV.story({
  duration: 33.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "h01"], [10.4, "h02"], [19.6, "h03"]],
});
