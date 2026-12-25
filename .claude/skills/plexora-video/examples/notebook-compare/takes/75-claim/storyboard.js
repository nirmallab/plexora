// A scene (scenes.html?part=claim). Narration i03 i04
PV.story({
  duration: 27.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "i03"], [10.6, "i04"]],
});
