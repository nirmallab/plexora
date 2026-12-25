// The named neighborhoods on one patient's tissue. Narration g07. State N2
PV.story({
  duration: 7.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 7.4, { from: -1 }),
  screenPoses: { IMG: [940, 480, 1.75], IN: [900, 500, 1.95] },
  screenCam: [[0, "IMG"], [7.4, "IN"]],
  voice: [[0.6, "g07"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NAME), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => press(UI.view("Image overlay")()), imageUp(NAME), () => press(vis("button", /^CRC_04$/)()), () => press(UI.opt("CRC_37")()), imageUp(NAME), () => press(vis("button", /^Filled$/)()), () => true, () => true, () => true), label: "the tissue", max: 120 }],
  ],
});
