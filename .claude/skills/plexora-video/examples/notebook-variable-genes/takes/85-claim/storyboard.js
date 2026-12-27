// A scene (scenes.html?part=claim). Narration i01 i02
PV.story({
  duration: 28.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "i01"], [15.8, "i02"]],
});
