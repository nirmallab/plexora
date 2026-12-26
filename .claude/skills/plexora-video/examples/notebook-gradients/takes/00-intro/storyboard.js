// A scene (scenes.html?part=intro). Narration a01-a07
PV.story({
  duration: 79.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.1, "a01"], [12.0, "a02"], [23.2, "a03"], [33.4, "a04"], [45.0, "a05"], [57.6, "a06"], [69.8, "a07"]],
});
