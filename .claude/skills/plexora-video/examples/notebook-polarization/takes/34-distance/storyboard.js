// How near the neighbor has to be. Narration d04. State K0, the pair chosen off film
const ready = drive(() => !!UI.view("By distance")(), pressed(UI.view("By distance")), drawn(/by distance to the nearest/), () => { const b = UI.acc("Data")(); return b.getAttribute("aria-expanded") === "true" || (press(b), false); },
  ...chosen(UI.side("Marker"), "PD-1"), drawn(/PD-1/), ...chosen(UI.side("Toward"), "PD-L1"), drawn(/PD-1 toward PD-L1/), () => true);
PV.story({
  duration: 15.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 15.4, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], CURVE: [900, 420, 1.6] },
  screenCam: [[0, "ALL"], [1.4, "ALL"], [2.6, "CURVE"], [15.4, "CURVE"]],
  voice: [[0.5, "d04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(POLAR), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "By distance", max: 120 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    [0.4, { do: "ring", sel: UI.view("By distance"), dur: 1.8, focus: false }],
    [4.0, { do: "ring", sel: UI.data("peak", 31, 39, 0.0, 0.112), dur: 4.4, focus: false }], [10.2, { do: "ring", sel: UI.data("fade", 43, 54, -0.04, 0.08), dur: 1.4, focus: false }],
  ],
});
