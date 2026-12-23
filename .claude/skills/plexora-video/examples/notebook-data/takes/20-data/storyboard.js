// Step 2, the Data page. The new dataset notebook opens Prepare data on Columns (scimapSetup.js);
// Data is clicked. Its projects and their status; Sample_03 removed and brought back (real: the
// toast's Undo); Add projects and Add another table ringed; Sample details opened, a column added,
// named "crop" and filled in (real: kept with the dataset). Narration c04, c06-c10.
const S = "main.sm-setup";
const SC = scrollEl(S, [[0, 0], [27.6, 0], [27.8, scrollTo(UI.samples, 300)]], 0.9);
PV.story({
  duration: 45.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 45.0, 0.2),
  tracks(s) { SC(s); },
  screenPoses: { RAIL: [830, 260, 1.4], PROJ: [830, 470, 1.4], ADD: [830, 600, 1.4], SHEET: [830, 560, 1.4], FOOT: [1100, 900, 1.5] },
  screenCam: [[0, "F"], [1.2, "F"], [1.8, "RAIL"], [5.6, "RAIL"], [6.4, "PROJ"], [19.0, "PROJ"], [19.8, "ADD"], [26.0, "ADD"],
              [26.4, "F"], [28.4, "F"], [29.2, "SHEET"], [44.2, "SHEET"], [45.0, "SHEET"]],
  voice: [[0.3, "c04"], [6.8, "c06"], [12.6, "c07"], [19.2, "c08"], [26.4, "c09"], [34.2, "c10"]],
  captions: [[0.5, 6.0, "A CSV table  ·  Data"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [1.8, { do: "ring", sel: () => document.querySelector("ol.sm-setup-steps"), dur: 2.2, focus: false }],
    ...PV.tap(4.0, UI.stepBtn("data"), { move: 0.8 }),
    [7.0, { do: "ring", sel: UI.projects, dur: 2.0, focus: false }],
    [9.4, { do: "move", to: off(() => document.querySelector(".sm-setup-prow[data-project] [class*=pill]"), 0, 40), dur: 0.8 }],
    [9.6, { do: "ring", sel: () => document.querySelector(".sm-setup-prow[data-project] [class*=pill]"), dur: 2.0 }],
    ...PV.tap(12.8, UI.pick("Sample_03"), { move: 0.8 }),
    ...PV.tap(14.6, UI.remove, { move: 0.6 }),
    ...PV.tap(16.4, UI.toastUndo, { move: 0.9 }),
    [19.6, { do: "move", to: off(UI.addProjects, 0, 34), dur: 0.8 }],
    [19.8, { do: "ring", sel: UI.addProjects, dur: 1.8 }],
    [22.4, { do: "move", to: off(UI.addTable, 120, 40), dur: 0.8 }],
    [22.6, { do: "ring", sel: UI.addTable, dur: 2.6, focus: false }],
    ...PV.tap(26.6, () => document.querySelector(UI.samples)?.querySelector("button, summary, [role=button]") || document.querySelector(UI.samples), { move: 0.9 }),
    [29.6, { do: "ring", sel: () => document.querySelector(".sm-setup-samples") || document.querySelector(UI.samples), dur: 3.0, focus: false }],
    ...PV.tap(34.4, UI.addColumn, { move: 0.8 }),
    [36.0, { do: "type", text: "crop", cps: 10 }],
    ...PV.tap(36.8, UI.cellOf(0), { move: 0.6 }),
    [37.9, { do: "type", text: "C06", cps: 10 }],
    ...PV.tap(38.4, UI.cellOf(1), { move: 0.4 }),
    [39.3, { do: "type", text: "C27", cps: 10 }],
    ...PV.tap(39.8, UI.cellOf(2), { move: 0.4 }),
    [40.7, { do: "type", text: "C37", cps: 10 }],
    keycap(41.3, "Tab", "Tab"),
    // the sheet saves 0.5 s after the last key: hold until the server has matched all three
    [41.6, { do: "wait", until: () => /3 of 3 images matched/.test(document.querySelector(".sm-setup-samples")?.textContent || ""), label: "saved", max: 10 }],
    [42.0, { do: "move", to: off(UI.importSheet, 0, 30), dur: 0.7 }],
    [42.2, { do: "ring", sel: UI.importSheet, dur: 1.8 }],
  ],
});
