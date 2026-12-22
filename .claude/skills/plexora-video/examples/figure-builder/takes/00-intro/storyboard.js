// The opening: the tissue in the three channels the takes show; gold frames drawn on it
// fly onto a page that lays itself out as the figure this video builds; then the four
// steps (scenes.html?part=p1). Narration a01-a03.
PV.story({
  duration: 16.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "a01"], [5.0, "a02"], [10.6, "a03"]],
});
