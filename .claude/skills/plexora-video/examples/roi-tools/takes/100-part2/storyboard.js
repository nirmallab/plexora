// Part 2's title (scenes.html?part=p2). Narration k01-k02.
PV.story({
  duration: 9.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "k01"], [5.0, "k02"]],
});
