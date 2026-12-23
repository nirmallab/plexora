// Step 4: the plot sidebar (scimapInspector.js, scimapFollow.js). At the notebook's top it
// shows the notebook summary; scrolled, it follows Cell composition (the step on the reading
// line); a click on the plot pins it. The view cards (Counts by click, 3 and 1 by key), How
// to read this, Display -> Horizontal (redraws, nothing runs), Copy the SCIMAP Pro call,
// Figure Builder (pointed at, not clicked), "]" twice. Narration h01-h06.
const CC = "Cell composition";
const SIDE_ = "aside.sm-inspector";
const acc = (name) => vis(`${SIDE_} .sm-ui-acc-head`, new RegExp("^" + name));
const SC = scrollEl(".sm-main", [[0, 0], [2.6, 0], [2.8, 160]], 0.9);
PV.story({
  duration: 29.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 29.0, 2.4, [[2.4, 29.0]]),
  tracks(s) { SC(s); },
  stepCards: [[0, 2.4, "Step 4", "The plot sidebar"]],
  screenPoses: { WIDE: [1250, 540, 1.25], SIDE: [1650, 500, 1.6], FOOT: [1650, 820, 1.6] },
  screenCam: [[0, "F"], [2.4, "F"], [3.2, "WIDE"], [6.4, "WIDE"], [7.0, "SIDE"], [15.6, "SIDE"], [16.2, "WIDE"],
              [19.0, "WIDE"], [19.6, "FOOT"], [24.8, "FOOT"], [25.4, "F"], [29.0, "F"]],
  voice: [[0.3, "h01"], [6.6, "h02"], [12.2, "h03"], [14.6, "h04"], [19.4, "h05"], [25.0, "h06"]],
  captions: [[4.6, 6.4, "Click a plot to pin it"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    [2.5, { do: "move", to: [1250, 700], dur: 0.8 }],
    [3.6, { do: "ring", sel: `${SIDE_} .sm-insp-head`, dur: 1.4, focus: false }],
    // a press on the figure's blank title row pins it (a press on a bar opens its drill menu)
    ...PV.tap(4.0, () => { const f = inStep(CC, "figure.sm-figure")(); if (!f) return null; const r = f.getBoundingClientRect(); return [r.left + r.width * 0.62, r.top + 24]; }, { move: 0.8, ring: false }),
    [5.3, { do: "ring", sel: ".sm-insp-pin", dur: 1.2 }],
    [6.8, { do: "ring", sel: `${SIDE_} .sm-insp-cards`, dur: 1.4, focus: false }],
    ...PV.tap(7.4, UI.card("counts"), { move: 0.7 }),
    keycap(9.8, "3"),
    keycap(11.0, "1"),
    ...PV.tap(11.6, acc("How to read this"), { move: 0.7 }),
    // closed again first: open, its text pushes Display below the sidebar's fold
    ...PV.tap(13.6, acc("How to read this"), { move: 0.3 }),
    ...PV.tap(14.6, acc("Display"), { move: 0.6 }),
    ...PV.tap(16.1, vis(`${SIDE_} .sm-ui-seg-opt`, "Horizontal"), { move: 0.6 }),
    [17.6, { do: "ring", sel: inStep(CC, "figure.sm-figure"), dur: 1.3, focus: false }],
    ...PV.tap(19.4, UI.copyCall, { move: 0.8 }),
    [21.6, { do: "move", to: UI.fb, dur: 0.8 }],
    [22.4, { do: "ring", sel: UI.fb, dur: 1.6 }],
    // up the sidebar to the gutter above the plot: hiding the sidebar widens the plot under the old spot (a hover label)
    [24.4, { do: "move", to: [1525, 300], dur: 0.9 }],
    keycap(25.6, "]"),
    keycap(27.2, "]"),
  ],
});
