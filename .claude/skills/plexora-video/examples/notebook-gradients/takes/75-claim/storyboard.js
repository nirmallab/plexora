// A scene (scenes.html?part=claim). Narration h01 h02
PV.story({
  duration: 24.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "h01"], [13.2, "h02"]],
});
