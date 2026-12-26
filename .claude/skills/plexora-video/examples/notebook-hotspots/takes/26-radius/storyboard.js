// A scene (scenes.html?part=radius). Narration c04
PV.story({
  duration: 14.9, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "c04"]],
});
