// The page the app exported (prep.mjs page, PNG at 300 DPI), whole; then into panel B
// until one page pixel is one screen pixel (scenes.html?part=result). Narration i01.
PV.story({
  duration: 11.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  voice: [[0.6, "i01"]],
});
