// Step 4, an image instead of a table: the start page says so and offers Import… (real: Plexora's
// Import sample dialog opens over the page), then Escape. Narration j05.
const IMG = "/Users/Shared/PlexoraNotebookData/Images/Sample_01.ome.tif";
PV.story({
  duration: 13.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 13.0, 0.2),
  screenPoses: { CARD: [960, 600, 1.75] },
  screenCam: [[0, "F"], [0.4, "F"], [1.2, "CARD"], [8.0, "CARD"], [8.8, "F"], [13.0, "F"]],
  voice: [[0.3 + 4.0, "j05"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    ...PV.tap(0.6, UI.path, { move: 0.8 }),
    [1.9, { do: "type", text: IMG, cps: 32 }],
    [3.9, { do: "wait", until: () => !!document.querySelector(".sm-start-found .sm-start-note"), label: "the file is read", max: 60 }],
    [4.6, { do: "ring", sel: () => document.querySelector(".sm-start-found .sm-start-note"), dur: 2.4, focus: false }],
    ...PV.tap(7.0, vis(".sm-start-found button", /Import/), { move: 0.8 }),
    [9.6, { do: "ring", sel: () => [...document.querySelectorAll(".modal.show .modal-content, dialog[open]")].pop(), dur: 1.8, focus: false }],
    keycap(11.8, "Escape", "Esc"),
  ],
});
