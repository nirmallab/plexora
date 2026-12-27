// A scene (scenes.html?part=claim). Narration j01 j02
PV.story({
  duration: 28.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "j01"], [12.9, "j02"]],
});
