// A scene (scenes.html?part=claim). Narration h03 h04
PV.story({
  duration: 28.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "h03"], [13.7, "h04"]],
});
