// The opening (scenes.html?part=p1): the title; one key per product; the five steps.
// Narration a01-a03.
PV.story({
  duration: 14.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "a01"], [3.6, "a02"], [6.6, "a03"]],
});
