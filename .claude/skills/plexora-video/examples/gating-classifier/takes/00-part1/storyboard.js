// Part 1's opening: what a gate is, on Sample_01's own cells and histograms
// (scenes.html?part=p1). Narration a01-a06.
PV.story({
  duration: 34.5, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "a01"], [3.0, "a02"], [9.3, "a03"], [14.1, "a04"], [20.9, "a05"], [27.2, "a06"]],
});
