// Part 2, chapter 4: import from QuPath. Sample_01_QuPath.geojson (QuPath's own export,
// build_demo_data.sh) given to Import: the dialog says how many land; Import; QuPath's
// classes arrive as categories. A file picker cannot be filmed: the file goes straight
// to the Import button's input. Narration o01-o03.
PV.story({
  duration: 20.6, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST, PANCK_G], 1); },
  hud: hud(P2, 5, [[0.4, 4, "From QuPath"]], 20.6),
  screenPoses: { PANEL: [200, 600, 1.9], DLG: [960, 540, 1.6] },
  screenCam: [[0, "F"], [0.3, "F"], [1.1, "PANEL"], [3.2, "PANEL"], [4.0, "DLG"], [14.6, "DLG"], [15.4, "F"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "o01"], [8.0, "o02"], [15.6, "o03"]],
  captions: [[1.4, 4.4, "Sample_01_QuPath.geojson"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [1.0, { do: "move", to: UI.importBtn, dur: 0.9 }],
    [1.9, { do: "ring", sel: "#roi_import_button", dur: 1.4 }],
    [3.0, { do: "files", sel: "#roi_import_file", paths: ["/Users/Shared/PlexoraROI/Sample_01/Sample_01_QuPath.geojson"] }],
    [8.6, { do: "ring", sel: ".roi-import-note", dur: 2.6 }],
    [8.8, { do: "move", to: ".roi-import-note", dur: 0.9 }],
    [11.4, { do: "ring", sel: ".roi-import-field", dur: 2.4 }],
    ...PV.tap(14.0, UI.dialogBtn("Import"), { move: 0.8 }),
    [16.0, { do: "ring", sel: "#roi_category_list", dur: 3.0 }],
  ],
});
