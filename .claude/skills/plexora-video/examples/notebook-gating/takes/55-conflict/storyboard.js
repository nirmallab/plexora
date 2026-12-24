// A scene (scenes.html?part=conflict). Narration g01-g04
PV.story({
  duration: 29.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 29.8, { from: 0.2 }),
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "g01"], [4.7, "g02"], [13.7, "g03"], [21.4, "g04"]],
});
