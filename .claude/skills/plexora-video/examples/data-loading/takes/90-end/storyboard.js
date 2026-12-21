// End card: the Plexora mark and wordmark, then "Explore and analyse spatial biology."
PV.story({
  duration: 6.4, hd: false, fadeIn: 0.01, fadeOut: 1.2,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "v21"]],
  sfx: [[0.2, "end"]],          // a warm low chord under the logo (mix.py)
});
