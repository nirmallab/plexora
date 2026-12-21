// Part 2's opening: when a threshold is not enough, and what the classifier reads
// (scenes.html?part=p2). Narration k01-k04.
PV.story({
  duration: 26.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.4, "k01"], [3.2, "k02"], [8.2, "k03"], [16.7, "k04"]],
});
