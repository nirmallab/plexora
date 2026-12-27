// A scene (scenes.html?part=intro). Narration a01-a03
window.VOICE_INTRO = Object.assign([2.6, 16.9, 25.6], { copies: [-0.1, 2.6, 8.0, 9.9], q: [3.1, 5.7], tree: 1.7, end: 8.4 });
PV.story({
  duration: 34.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[2.6, "a01"], [16.9, "a02"], [25.6, "a03"]],
});
