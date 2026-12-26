// A scene (scenes.html?part=intro). Narration a01-a07
PV.story({
  duration: 70.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.1, "a01"], [14.0, "a02"], [22.4, "a03"], [32.8, "a04"], [41.0, "a05"], [50.4, "a06"], [64.1, "a07"]],
});
