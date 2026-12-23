// Back in Plexora: Pro, the account, and SCIMAP Pro's seat added by the same connection.
// Narration d07, d08.
const SC = scroll([[0, 0], [2.6, 180]]);
PV.story({
  duration: 7.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 7.6, 0),
  tracks(s) { SC(s); },
  screenPoses: { PLAN: [1086, 380, 1.55], SMP: [1086, 520, 1.55] },
  screenCam: [[0, "PLAN"], [2.6, "PLAN"], [3.3, "SMP"], [7.6, "SMP"]],
  voice: [[0.3, "d07"], [3.3, "d08"]],
  cues: [
    [0.4, { do: "ring", sel: UI.plan, dur: 2.2, focus: false }],
    [3.6, { do: "ring", sel: UI.smp, dur: 3.4, focus: false }],
  ],
});
