// The opening and Step 1, animated (scenes/scenes.html?part=intro): the title
// "How to load your data" with the five steps beneath it; then the hook (one
// real image builds channel by channel, its mask and cell table join it); then
// Step 1 (a folder per sample; sample folders make a dataset). The scene is a
// pure function of time; this storyboard drives it, adds the kit's step card
// and places the narration (vo_script.json; times from vo/durations.json).
// Scene times after the opening are u = t - 5.0 (scenes.html OFF).
const OFF = 5.0;
PV.story({
  duration: 25.0 + OFF, hd: false, fadeIn: 0.6, fadeOut: 0.01,
  async setup() { await window.sceneReady; },
  tracks(s) { window.renderScene(s); },
  stepCards: [[8.9 + OFF, 2.4, "Step 1", "Prepare your data"]],
  voice: [[0.4, "v00"], ...[[1.0, "v01"], [4.3, "v02"], [9.1, "v03"], [11.3, "v04"], [20.2, "v05"]].map(([t, id]) => [t + OFF, id])],
});
