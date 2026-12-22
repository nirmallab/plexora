// The opening: the title; the sample (C39's Hoechst) and the question; the five kinds of
// problem QC looks for, named as the voice names them; then the five steps
// (scenes.html?part=p1). Narration a01-a03.
PV.story({
  duration: 22.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "a01"], [5.4, "a02"], [15.4, "a03"]],
});
