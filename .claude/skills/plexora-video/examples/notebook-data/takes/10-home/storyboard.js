// Step 1: the start page. Plexora's home with nothing open; Tools -> Single-cell analysis is
// pressed, not sent (it opens another page: the start page, take 12). Narration b01.
PV.story({
  duration: 8.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 8.0, 2.4),
  stepCards: [[0, 2.4, "Step 1", "The start page"]],
  screenPoses: { MENU: [600, 320, 1.35] },
  screenCam: [[0, "F"], [2.4, "F"], [3.2, "MENU"], [8.0, "MENU"]],
  voice: [[0.3, "b01"]],
  captions: [[4.4, 7.8, "Tools → Single-cell analysis"]],
  cues: [
    [2.2, { do: "cursor", show: true }],
    ...PV.tap(2.4, UI.toolsMenu, { move: 1.0, ring: false }),
    ...PV.tap(4.4, () => document.querySelector('.dropdown-menu.show a.dropdown-item[data-tool="scimap"]') || UI.toolsScimap(), { move: 0.9, press: true }),
  ],
});
