// A scene (scenes.html?part=which). Narration g01
PV.story({
  duration: 21.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "g01"]],
});
