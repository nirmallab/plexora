// On the offline computer: a device report per product (scenes/term.html?part=fp).
// Narration f03, f04.
PV.story({
  duration: 10.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  hud: hud(5, 10.4, 0),
  screenPoses: { TOP: [800, 400, 1.35] },
  screenCam: [[0, "TOP"], [10.4, "TOP"]],
  voice: [[0.3, "f03"], [4.6, "f04"]],
});
