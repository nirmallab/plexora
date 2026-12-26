// A scene (scenes.html?part=intro). Narration a01-a08
PV.story({
  duration: 89.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[3.1, "a01"], [12.4, "a02"], [22.4, "a03"], [32.6, "a04"], [42.8, "a05"], [53.0, "a06"], [67.0, "a07"], [81.0, "a08"]],
});
