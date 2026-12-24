// A scene (scenes.html?part=kb). Narration d01 d02 d03 d04 d05
PV.story({
  duration: 54.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 54.4, { from: 0.6 }),
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "d01"], [12.9, "d02"], [26.1, "d03"], [32.6, "d04"], [44.2, "d05"]],
});
