// A scene (scenes.html?part=chance). Narration e01 e02
PV.story({
  duration: 22.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "e01"], [14.9, "e02"]],
});
