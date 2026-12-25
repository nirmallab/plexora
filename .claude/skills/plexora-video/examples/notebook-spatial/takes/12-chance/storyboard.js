// A scene (scenes.html?part=chance). Narration d01 d02 d03
PV.story({
  duration: 21.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 21.8, { from: 0.6 }),
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "d01"], [7.3, "d02"], [16.7, "d03"]],
});
