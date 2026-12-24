// A scene (scenes.html?part=radius). Narration r01 r02
PV.story({
  duration: 18.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: { label: "Check quality", from: -0.5, to: 99, total: 7, at: "bottom-left", chapters: [[0, "Settings"]], progress: () => 1 },
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.5, "r01"], [8.4, "r02"]],
});
