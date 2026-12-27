// A scene (scenes.html?part=intro). Narration a01-a06
PV.story({
  duration: 81.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.0, "a01"], [13.8, "a02"], [26.1, "a03"], [41.4, "a04"], [57.2, "a05"], [73.0, "a06"]],
});
