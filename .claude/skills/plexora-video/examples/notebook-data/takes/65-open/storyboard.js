// Step 4: data already in Plexora, from the start page at ?new=1. Open project's menu (Escape),
// Open dataset's menu (Escape), Recent and All notebooks ringed, then Open dataset -> CRC pressed,
// not sent (prep.mjs newctx nb2 crc makes the notebook it opens). Narration j01-j02.
const ITEM = (text) => () => [...document.querySelectorAll(".sm-menu button, [role=menu] button, [role=menuitem]")]
  .find((b) => b.offsetParent && b.textContent.trim().startsWith(text));
PV.story({
  duration: 18.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 18.0, 2.4),
  stepCards: [[0, 2.4, "Step 4", "Already in Plexora"]],
  screenPoses: { ALT: [960, 640, 1.45] },
  screenCam: [[0, "F"], [2.4, "F"], [3.0, "ALT"], [17.2, "ALT"], [18.0, "ALT"]],
  voice: [[0.3, "j01"], [7.0, "j02"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    ...PV.tap(2.6, UI.openProject, { move: 0.9 }),
    [4.2, { do: "ring", sel: UI.menu, dur: 2.0, focus: false }],
    keycap(6.4, "Escape", "Esc"),
    ...PV.tap(7.0, UI.openDataset, { move: 0.7 }),
    [8.4, { do: "ring", sel: UI.menu, dur: 1.6, focus: false }],
    keycap(10.2, "Escape", "Esc"),
    [10.6, { do: "move", to: off(UI.recent, 0, 10), dur: 0.8 }],
    [10.8, { do: "ring", sel: UI.recent, dur: 1.6, focus: false }],
    [12.4, { do: "ring", sel: UI.allNotebooks, dur: 1.4 }],
    ...PV.tap(14.0, UI.openDataset, { move: 0.8 }),
    ...PV.tap(15.6, ITEM("CRC"), { move: 0.6, press: true }),
  ],
});
