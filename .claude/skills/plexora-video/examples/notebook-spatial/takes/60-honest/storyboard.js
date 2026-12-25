// A scene (scenes.html?part=honest). Narration i01-i04
PV.story({
  duration: 37.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 37.8, { from: 0.6 }),
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "i01"], [9.1, "i02"], [17.7, "i03"], [32.2, "i04"]],
});
