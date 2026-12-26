// Tumor's pairs climb as the circle grows, the immune ones stay. Narration f06 f07. State J1, computed off film
PV.story({
  duration: 24.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 24.0, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.5], LOW: [860, 500, 1.8], TOP: [900, 330, 1.8] },
  screenCam: [[0, "RES"], [5.2, "RES"], [6.4, "LOW"], [15.6, "LOW"], [16.8, "TOP"], [24.0, "TOP"]],
  voice: [[0.5, "f06"], [16.2, "f07"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => !!UI.view("Across radii")(), () => press(UI.view("Across radii")()), () => drawn(/by radius/)() || !!within(INTER, "button", /^Compute$/)(), () => { const b = within(INTER, "button", /^Compute$/)(); return b ? press(b) : true; }, drawn(/by radius/), () => true), label: "the curves", max: 120 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 900], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.data("zero", 8, 103, -0.13, 0.13), dur: 1.6, focus: false }],
    [2.7, { do: "ring", sel: UI.data("own", 28.6, 31.4, -4.0, 1.4), dur: 2.0, focus: false }],
    [6.6, { do: "ring", sel: UI.data("near", 8.6, 11.4, -4.0, -2.3), dur: 3.6, focus: false }],
    [11.2, { do: "ring", sel: UI.data("far", 98.4, 101.4, -1.4, -0.7), dur: 3.4, focus: false }],
    [16.8, { do: "ring", sel: UI.data("top", 8.4, 102, 0.3, 1.3), dur: 6.0, focus: false }],
  ],
});
