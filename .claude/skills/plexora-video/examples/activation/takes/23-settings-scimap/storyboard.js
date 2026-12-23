// Back in Settings (Plexora now Pro): SCIMAP Pro's own card below Plexora's. Paste its
// key, Activate; the card turns Pro. Narration c08-c10.
const SC = scroll([[0, 0], [0.4, 180], [8.6, 60]]);
PV.story({
  duration: 12.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 12.4, 0),
  tracks(s) { SC(s); },
  screenPoses: { SMP: [1086, 520, 1.6], BOTH: [1086, 470, 1.2] },
  screenCam: [[0, "F"], [0.8, "F"], [1.5, "SMP"], [8.6, "SMP"], [9.4, "BOTH"], [12.4, "BOTH"]],
  voice: [[0.3, "c08"], [5.3, "c09"], [8.9, "c10"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [1.6, { do: "ring", sel: UI.smp, dur: 3.2, focus: false }],
    ...PV.tap(5.4, UI.smpKey, { move: 0.9 }),
    ...paste(6.6, UI.smpKey, KEY_SMP),
    ...PV.tap(7.1, UI.smpActivate, { move: 0.6 }),
    [9.4, { do: "ring", sel: UI.plan, dur: 2.6, focus: false }],
    [9.6, { do: "ring", sel: UI.smp, dur: 2.6, focus: false }],
  ],
});
