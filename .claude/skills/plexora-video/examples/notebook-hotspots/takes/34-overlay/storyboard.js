// The map on the image, close enough to see cells. Narration d03. State H1
// cells filled, not outlined: an outline is one screen pixel, too thin to see at three pixels to one
const filled = drive(pressed(UI.view("Image overlay")), () => !!UI.mode("Filled")(), pressed(UI.mode("Filled")), () => true);
const map = mapOf("All on one map", "CRC_26", 2.2); let set = false;
const ready = () => (set || (set = filled())) && map();
const page = scrollEl(UI.main, [[0, scrollTo(step(HOT), 110)]]), near = wheelIn(2.8, 2.4, 6, 0.815, 0.3);
PV.story({
  duration: 7.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 7.0, { from: -1 }),
  screenPoses: { MAP: [950, 440, 1.6] },
  screenCam: [[0, "MAP"], [7.0, "MAP"]],
  voice: [[0.5, "d03"]],
  tracks(s) { page(s); near(s); },
  cues: [
    [0.02, { do: "wait", until: ready, label: "the map", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1100, 200], dur: 0.05 }],
    ...PV.tap(0.4, UI.mode("Image overlay"), { move: 0.6 }), [1.7, { do: "wait", until: imageUp(HOT), label: "the image", max: 90 }], [1.8, { do: "move", to: [1330, 900], dur: 0.7 }],
  ],
});
