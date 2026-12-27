// A scene (scenes.html?part=nests). Narration d01
PV.story({
  duration: 15.1, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "d01"]],
});
