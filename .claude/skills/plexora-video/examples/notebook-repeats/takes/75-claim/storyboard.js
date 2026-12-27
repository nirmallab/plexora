// A scene (scenes.html?part=claim). Narration i01 and i02
PV.story({
  duration: 25.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "i01"], [13.6, "i02"]],
});
