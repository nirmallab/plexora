// A scene (scenes.html?part=design). Narration h01 h02
PV.story({
  duration: 28.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "h01"], [14.8, "h02"]],
});
