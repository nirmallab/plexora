// Step 3, end: back in the viewer, now with the mask and the data. Three more channels
// come up; Centroids (cell positions from the data table), then Outlines (the
// segmentation mask); the camera settles on the field Scene 1 showed. Then
// File -> Samples..., where every image added is kept: Samples opens another
// page, so its press is the last beat. Windows are raw 16-bit units from the
// image's own percentiles (README).
// UI it depends on: #cell_point_size, #cell_mode_centroids, #cell_mode_outlines,
// #navbarFileDropdown, the File menu's a[href="/open_project"] ("Samples...").
const samples = () => document.querySelector("#navbarFileDropdown")?.parentElement.querySelector('a[href="/open_project"]');
PV.story({
  duration: 10.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  // Centroids at the default size bury the tissue at whole-image zoom: the
  // viewer's own Point size control, at its smallest, before frame 0.
  async setup(h) {
    await h.sb.applyLaunchChannels([{ name: "DNA_6", color: "#3a5596", range: [4000, 30000] }], { silent: true });
    const r = document.querySelector("#cell_point_size");
    if (r) { r.value = "0.4"; r.dispatchEvent(new Event("input", { bubbles: true })); r.dispatchEvent(new Event("change", { bubbles: true })); }
  },
  screenPoses: { MENU: [480, 270, 2.0] },
  screenCam: [[0, "F"], [7.0, "F"], [7.8, "MENU"]],
  imagePoses: { whole: [1255, 1570, 3700], field: [1200, 1350, 760] },
  imageCam: [[0, "whole"], [4.5, "whole"], [6.8, "field"]],
  voice: [[2.2, "v11a"], [4.3, "v11b"], [7.0, "v12"]],
  cues: [
    [0.6, { do: "channels", list: [["DNA_6", "#3a5596", [4000, 30000]], ["ECAD", "#2ee86b", [2000, 60000]],
                                   ["CD45", "#ff2b2b", [1100, 60000]], ["SMA", "#22d3ee", [1500, 60000]]] }],
    [0.7, { do: "windows", slots: { 1: [2000, 9000], 2: [1100, 3800], 3: [1500, 9000] }, dur: 1.0 }],
    [0.8, { do: "cursor", show: true }],
    ...PV.tap(0.9, "#cell_mode_centroids", { move: 1.0 }),
    ...PV.tap(3.1, "#cell_mode_outlines", { move: 0.8 }),
    ...PV.tap(6.9, "#navbarFileDropdown", { move: 1.1 }),
    ...PV.tap(8.8, samples, { move: 0.8, press: true }),
  ],
});
