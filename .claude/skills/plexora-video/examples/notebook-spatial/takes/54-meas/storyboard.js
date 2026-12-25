// The distances as measured, then against chance. Narration h05 h06 h07. State C2, its settings open
const forest = () => { const g = UI.plot(COMP)(); return !!g?.querySelector(".main-svg") && !!within(COMP, "button", /^Rerun$/)(); };
const chance = () => forest() && /Difference in distance against chance/.test(step(COMP)().innerText);
PV.story({
  duration: 34.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 34.4, { from: -1 }),
  screenPoses: { FORM: [940, 380, 1.6], RES: [950, 440, 1.4], ROW: [870, 330, 1.75], WIDE: [950, 470, 1.25] },
  screenCam: [[0, "FORM"], [5.9, "FORM"], [6.0, "RES"], [6.6, "RES"], [7.8, "ROW"], [12.4, "ROW"], [14.0, "RES"], [21.8, "WIDE"], [22.9, "FORM"], [27.0, "FORM"], [27.1, "RES"], [34.4, "RES"]],
  voice: [[0.5, "h05"], [13.4, "h06"], [22.9, "h07"]],
  tracks: scrollEl(UI.main, [[0, null], [0.12, scrollTo(step(COMP), 110)], [5.92, scrollTo(step(COMP), 110)], [24.0, scrollTo(step(COMP), 110)], [27.02, scrollTo(step(COMP), 110)]], 0.03),
  cues: [
    [0.02, { do: "wait", until: drive(() => press(step(COMP)()?.querySelector(".sm-cog")), () => !!UI.row(COMP, "Distance")()), label: "the settings", max: 60 }],
    [0.2, { do: "cursor", show: true }], [0.2, { do: "move", to: [1240, 500], dur: 0.05 }],
    [1.4, { do: "ring", sel: UI.row(COMP, "Spatial step"), dur: 1.9, focus: false }], [3.5, { do: "ring", sel: UI.row(COMP, "Distance"), dur: 1.4, focus: false }],
    ...PV.tap(4.4, within(COMP, "button", /^Close settings$/), { move: 0.8, ring: false }),
    [5.9, { do: "wait", until: forest, label: "the result", max: 60 }],
    [6.2, { do: "move", to: [1240, 640], dur: 0.8 }],
    [8.0, { do: "ring", sel: UI.line(COMP, "Epithelial to CD4 T cell"), dur: 5.0, focus: false }],
    ...PV.tap(22.0, within(COMP, ".sm-cog"), { move: 1.0, ring: false }),
    [23.8, { do: "wait", until: () => !!UI.row(COMP, "Distance")(), label: "the settings", max: 60 }],
    ...PV.tap(24.2, within(COMP, "button", /^Against chance$/), { move: 0.7 }),
    ...PV.tap(25.4, within(COMP, "button", /^Run as v/), { move: 0.7, ring: false }),
    [27.0, { do: "wait", until: chance, label: "against chance", max: 120 }],
    [27.4, { do: "move", to: [1240, 640], dur: 0.8 }],
  ],
});
