// Step 6: save, and start again. "Saved" in the top bar (settings save as they change);
// Save data (scimapWorkspace.js): the data (All cells, saved; Immune, ticked, not saved yet),
// the notebook as Jupyter .ipynb, Save (real: written inside the demo's results folder; the
// wait cue cuts it); the Notebook menu: the dataset's two notebooks, New notebook..., Rename,
// Export... Narration j01-j03.
const DLG = ".sm-dialog";
const inDlg = (sel, text) => vis(`${DLG} ${sel}`, text);
const rowOf = (label) => () => document.querySelector(`${DLG} input[aria-label="Save ${label}"]`)?.closest("label, li, .sm-save-row, div");
PV.story({
  duration: 24.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 24.0, 2.4, [[4.4, 24.0]]),
  stepCards: [[0, 2.4, "Step 6", "Save"]],
  screenPoses: { SAVED: [330, 200, 1.8], DLG: [963, 544, 1.35], NB: [1420, 400, 1.5] },
  screenCam: [[0, "F"], [2.4, "F"], [3.0, "SAVED"], [4.6, "SAVED"], [5.2, "F"], [5.8, "F"], [6.4, "DLG"], [14.6, "DLG"],
              [15.2, "F"], [16.0, "F"], [16.6, "NB"], [23.4, "NB"], [24.0, "NB"]],
  voice: [[0.3, "j01"], [4.8, "j02"], [15.6, "j03"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    [2.9, { do: "ring", sel: UI.saved, dur: 1.6 }],
    ...PV.tap(4.4, UI.save, { move: 0.9 }),
    [6.8, { do: "ring", sel: rowOf("Immune"), dur: 1.8, focus: false }],
    [8.8, { do: "ring", sel: () => document.querySelector(`${DLG} .sm-format`)?.parentElement, dur: 2.0, focus: false }],
    ...PV.tap(10.4, inDlg("button.sm-format", "Jupyter notebook"), { move: 0.8 }),
    ...PV.tap(12.4, inDlg("button.sm-btn-primary", "Save"), { move: 0.8 }),
    // off the plot the dialog covers before it closes (a bar under a resting pointer shows its hover label)
    [13.55, { do: "move", to: [1525, 790], dur: 0.12 }],
    [13.7, { do: "wait", until: () => !document.querySelector(DLG), label: "Save data", max: 120 }],
    ...PV.tap(15.2, UI.nbMenu, { move: 0.8 }),
    [16.8, { do: "ring", sel: () => document.querySelector(".sm-menu-item.is-current")?.parentElement, dur: 1.6, focus: false }],
    [18.6, { do: "move", to: off(UI.menuItem("New notebook…"), 30, 0), dur: 0.6 }],
    [18.9, { do: "ring", sel: UI.menuItem("New notebook…"), dur: 1.0 }],
    [20.2, { do: "move", to: off(UI.menuItem("Rename"), 30, 0), dur: 0.5 }],
    [21.0, { do: "move", to: off(UI.menuItem("Export…"), 30, 0), dur: 0.6 }],
    keycap(23.0, "Escape", "Esc"),
  ],
});
