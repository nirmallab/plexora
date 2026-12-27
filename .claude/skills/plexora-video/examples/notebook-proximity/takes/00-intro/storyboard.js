// A scene (scenes.html?part=intro). Narration a01-a06
PV.story({
  duration: 83.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.0, "a01"], [14.8, "a02"], [29.1, "a03"], [40.3, "a04"], [47.2, "a05"], [61.0, "a06"]],
});
