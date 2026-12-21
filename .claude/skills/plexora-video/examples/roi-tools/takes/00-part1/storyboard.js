// Part 1's opening: what regions of interest are for, on Sample_01's own image, the
// two regions QuPath exported for it and one gland (scenes.html?part=p1). Narration a01-a03.
PV.story({
  duration: 15.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "a01"], [4.4, "a02"], [7.6, "a03"]],
});
