// The opening: "Getting around the viewer", the three parts and nine steps,
// then the question the tour follows (scenes.html?part=intro). Narration v00, v01.
PV.story({
  duration: 11.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "v00"], [6.6, "v01"]],
});
