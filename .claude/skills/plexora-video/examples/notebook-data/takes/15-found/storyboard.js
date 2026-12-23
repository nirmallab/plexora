// Step 2: a CSV table. The CRC folder's path is typed; the start page reads it (Found: three
// tables, the dataset named after the folder); Sample_03 is unticked and ticked again; Create
// dataset notebook is pressed, not sent (prep.mjs tables crc does what it does). Narration c01-c03.
const CRC = "/Users/Shared/PlexoraNotebookData/CRC";
PV.story({
  duration: 25.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 25.0, 2.4),
  stepCards: [[0, 2.4, "Step 2", "A CSV table"]],
  screenPoses: { CARD: [960, 600, 1.75], FOUND: [960, 600, 1.7] },
  screenCam: [[0, "F"], [2.4, "F"], [3.0, "CARD"], [5.6, "CARD"], [6.6, "FOUND"], [23.8, "FOUND"], [24.6, "F"], [25.0, "F"]],
  voice: [[0.3, "c01"], [9.6, "c02"], [17.2, "c03"]],
  captions: [[0.5, 2.3, "Orion colorectal cancer · 3 images · 3 tables"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    ...PV.tap(2.6, UI.path, { move: 0.8 }),
    [3.9, { do: "type", text: CRC, cps: 28 }],
    [5.6, { do: "wait", until: () => !!document.querySelector(".sm-start-found .sm-start-table"), label: "the folder is read", max: 60 }],
    [6.0, { do: "move", to: off(UI.foundTables, 380, 0), dur: 0.9 }],
    [7.2, { do: "ring", sel: UI.foundTables, dur: 2.2, focus: false }],
    [10.2, { do: "ring", sel: () => document.querySelector(".sm-start-name-row"), dur: 2.4 }],
    [13.4, { do: "ring", sel: UI.foundTables, dur: 2.6, focus: false }],
    ...PV.tap(17.4, UI.foundTick("Sample_03"), { move: 0.9 }),
    [18.8, { do: "ring", sel: UI.foundCount, dur: 1.2 }],
    ...PV.tap(19.6, UI.foundTick("Sample_03"), { move: 0.4 }),
    ...PV.tap(21.4, UI.foundGo, { move: 0.9, press: true }),
  ],
});
