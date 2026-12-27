// A scene (scenes.html?part=flip). Narration g04
PV.story({
  duration: 23.7, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "g04"]],
});
