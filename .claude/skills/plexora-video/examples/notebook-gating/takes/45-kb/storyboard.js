// A scene (scenes.html?part=kb). Narration e01-e05
PV.story({
  duration: 45.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 45.6, { from: 0.6 }),
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "e01"], [5.7, "e02"], [19.8, "e03"], [28.2, "e04"], [35.9, "e05"]],
});
