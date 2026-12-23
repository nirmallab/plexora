// The opening (scenes.html?part=p1): the title over the three tables' cells, then the five steps,
// with the two kinds of input under steps 2 and 3. Narration a01-a02.
PV.story({
  duration: 16.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.3, "a01"], [4.4, "a02"]],
});
