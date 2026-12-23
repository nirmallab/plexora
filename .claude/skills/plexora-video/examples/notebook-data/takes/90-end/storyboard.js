// The closing line, then the logo card (scenes.html?part=end). Narration z01.
PV.story({
  duration: 10.0, hd: false, fadeIn: 0.01, fadeOut: 1.2,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "z01"]],
  sfx: [[4.3, "end"]],
});
