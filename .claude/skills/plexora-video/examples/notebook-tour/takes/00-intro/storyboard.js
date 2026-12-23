// The opening (scenes.html?part=p1): the title over the three crops, then the six steps.
// Narration a01-a02.
PV.story({
  duration: 14.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.3, "a01"], [3.6, "a02"]],
});
