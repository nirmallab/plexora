// A scene (scenes.html?part=edge). Narration f03 f04 f05
PV.story({
  duration: 19.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: { label: "Check quality", from: -0.5, to: 99, total: 7, at: "bottom-left", chapters: [[0, "Position and edges"]], progress: () => 6 },
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "f03"], [6.5, "f04"], [11.8, "f05"]],
});
