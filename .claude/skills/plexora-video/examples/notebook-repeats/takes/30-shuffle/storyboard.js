// A scene (scenes.html?part=shuffle). Narration d01 and d02
PV.story({
  duration: 29.1, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "d01"], [21.0, "d02"]],
});
