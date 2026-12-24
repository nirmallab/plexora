// A scene (scenes.html?part=compare). Narration h01 h02 h03
PV.story({
  duration: 28.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 28.4, { from: 0.6 }),
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "h01"], [14.8, "h02"], [19.6, "h03"]],
});
