// The opening: Sample_01's own cells painted in by phenotype, the legend counting them,
// then the CD8 T cells alone (scenes.html?part=p1). Narration a01-a03.
PV.story({
  duration: 15.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "a01"], [5.6, "a02"], [10.0, "a03"]],
});
