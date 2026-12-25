// A scene (scenes.html?part=ask). Narration b01-b04
PV.story({
  duration: 20.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "b01"], [7.7, "b02"], [12.2, "b03"], [16.9, "b04"]],
});
