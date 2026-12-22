// The opening: the title; a raw field of Sample_01; a scan line turns its pixels into the
// cells the run found (their outlines), while the table fills; the four steps
// (scenes.html?part=p1). Narration a01-a03.
PV.story({
  duration: 19.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "a01"], [6.0, "a02"], [12.6, "a03"]],
});
