// Step 3, a SpatialData store (.zarr; SCIMAP Pro). Start page at ?new=1, the store's path typed,
// Found reads its table; Create notebook pressed, not sent (prep.mjs tables zarr). Narration i01-i02.
const ZARR = "/Users/Shared/PlexoraNotebookData/SpatialData/ovarian_xenium.zarr";
PV.story({
  duration: 15.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 15.0, 0.2),
  screenPoses: { CARD: [960, 600, 1.75] },
  screenCam: [[0, "F"], [0.4, "F"], [1.2, "CARD"], [14.2, "CARD"], [15.0, "CARD"]],
  voice: [[0.3, "i01"], [7.6, "i02"]],
  captions: [[4.0, 7.2, "SpatialData (.zarr) · SCIMAP Pro"], [8.0, 13.6, "Public Xenium ovarian cancer · a 2 × 1.2 mm crop"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    ...PV.tap(0.6, UI.path, { move: 0.8 }),
    [1.9, { do: "type", text: ZARR, cps: 32 }],
    [4.0, { do: "wait", until: () => !!document.querySelector(".sm-start-found .sm-start-table"), label: "the store is read", max: 60 }],
    [4.4, { do: "move", to: off(() => document.querySelector(".sm-start-found .sm-start-table-meta"), 0, 36), dur: 0.9 }],
    [8.2, { do: "ring", sel: () => document.querySelector(".sm-start-found .sm-start-table"), dur: 3.0, focus: false }],
    ...PV.tap(12.2, UI.foundGo, { move: 0.9, press: true }),
  ],
});
