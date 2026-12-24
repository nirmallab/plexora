// A scene (scenes.html?part=cycles). Narration c01 c02 c03
PV.story({
  duration: 21.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: { label: "Check quality", from: -0.5, to: 99, total: 7, at: "bottom-left", chapters: [[0, "Cells and cycles"]], progress: () => 3 },
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "c01"], [9.3, "c02"], [15.6, "c03"]],
});
