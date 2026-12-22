// The closing lines, then the logo card (scenes.html?part=end). Narration z01.
PV.story({
  duration: 11.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "z01"]],
  sfx: [[6.4, "end"]],
});
