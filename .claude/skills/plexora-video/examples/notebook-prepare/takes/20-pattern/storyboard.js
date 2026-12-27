// A scene (scenes.html?part=pattern). Narration c01
PV.story({
  duration: 19.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "c01"]],
});
