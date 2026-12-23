// Settings opens on Data. Account in the rail; the plan says Free; Add a licence ->
// Licence key; paste the key, Activate; the plan card turns Pro and the account shows.
// Narration c02-c06.
const SC = scroll([[0, 0], [0.5, 240], [3.0, 0], [5.4, 400], [11.2, 0]]);
PV.story({
  duration: 16.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 16.0, 0),
  tracks(s) { SC(s); },
  screenPoses: { RAIL: [700, 700, 1.4], PLAN: [1086, 380, 1.55], ADD: [1086, 640, 1.45] },
  screenCam: [[0, "F"], [1.2, "F"], [1.9, "RAIL"], [3.2, "RAIL"], [3.9, "PLAN"], [5.3, "PLAN"], [6.1, "ADD"],
              [11.0, "ADD"], [11.8, "PLAN"], [16.0, "PLAN"]],
  voice: [[0.5, "c02"], [3.5, "c03"], [5.5, "c04"], [8.1, "c05"], [11.9, "c06"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    ...PV.tap(1.4, UI.rail, { move: 0.9 }),
    [3.9, { do: "ring", sel: UI.plan, dur: 1.5, focus: false }],
    ...PV.tap(6.3, UI.tab("key"), { move: 0.9 }),
    ...PV.tap(8.2, UI.key, { move: 0.8 }),
    ...paste(9.4, UI.key, KEY_PLX),
    ...PV.tap(10.0, UI.activate, { move: 0.7 }),
    [12.2, { do: "ring", sel: UI.plan, dur: 2.0, focus: false }],
    [14.0, { do: "ring", sel: UI.account, dur: 1.8, focus: false }],
  ],
});
