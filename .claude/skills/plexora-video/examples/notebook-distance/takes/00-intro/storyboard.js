// A scene (scenes.html?part=intro). Narration a01-a08
PV.story({
  duration: 96.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.1, "a01"], [12.6, "a02"], [24.7, "a03"], [36.4, "a04"], [52.6, "a05"], [71.0, "a06"], [78.5, "a07"], [86.9, "a08"]],
});
