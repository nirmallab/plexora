// Every cell's angle. Narration d05. State K0, the pair chosen off film
const ready = drive(() => !!UI.view("Rose")(), pressed(UI.view("Rose")), drawn(/angle to its neighbors/), () => { const b = UI.acc("Data")(); return b.getAttribute("aria-expanded") === "true" || (press(b), false); },
  ...chosen(UI.side("Marker"), "PD-1"), drawn(/PD-1/), ...chosen(UI.side("Toward"), "PD-L1"), drawn(/PD-1 toward PD-L1/), () => true);
PV.story({
  duration: 11.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 11.8, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], ROSE: [830, 460, 1.5] },
  screenCam: [[0, "ALL"], [1.2, "ALL"], [2.4, "ROSE"], [11.8, "ROSE"]],
  voice: [[0.5, "d05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(POLAR), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "Rose", max: 120 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    [0.4, { do: "ring", sel: UI.view("Rose"), dur: 1.8, focus: false }],
  ],
});
