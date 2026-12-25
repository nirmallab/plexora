// A scene (scenes.html?part=intro). Narration a01-a04
PV.story({
  duration: 33.5, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.2, "a01"], [9.1, "a02"], [19.2, "a03"], [27.3, "a04"]],
});
