// Step 3: Connect: the default way under Add a licence. Connect this device; the short
// code appears with the portal's link (Plexora opens it in the browser).
// Narration d01-d03.
const SC = scroll([[0, 0], [2.6, 400]]);
PV.story({
  duration: 15.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  stepCards: [[0, 2.4, "Step 3", "Or sign in instead"]],
  hud: hud(3, 15.2, 2.6),
  tracks(s) { SC(s); },
  screenPoses: { ADD: [1086, 640, 1.45], CODE: [1265, 560, 1.75] },
  screenCam: [[0, "F"], [2.6, "F"], [3.4, "ADD"], [8.6, "ADD"], [9.4, "CODE"], [15.2, "CODE"]],
  voice: [[0.3, "d01"], [4.8, "d02"], [9.3, "d03"]],
  cues: [
    [2.6, { do: "cursor", show: true }],
    [5.0, { do: "ring", sel: UI.tab("connect"), dur: 1.6 }],
    [5.0, { do: "move", to: UI.tab("connect"), dur: 0.9 }],
    ...PV.tap(6.8, UI.connect, { move: 0.9 }),
    [9.6, { do: "ring", sel: UI.codeBox, dur: 5.0, focus: false }],
  ],
});
