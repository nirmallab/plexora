// Step 6: channel names, on New_image (C34 with the names taken out of its
// OME-XML, so the rows read Channel 1, Channel 2 ...). Upload channel names ->
// Browse -> channel_names.csv (one name per line, in order) -> Open; the names
// fill in without a reload. Narration v17-v19.
// UI: #channels_upload_icon, the "Channel names" dialog's Browse button,
// the explorer's .plx-explorer-name rows and .plx-explorer-primary (Open).
const byText = (sel, text) => () => [...document.querySelectorAll(sel)].find((e) => e.innerText.trim().startsWith(text));
PV.story({
  duration: 16.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  // New_image's first open leaves Channel 1 on a collapsed window (black): the
  // rows it opens with, Channel 1 (Hoechst) given Sample_01's nucleus window
  async setup(h) {
    await UI.channels(h, [["Channel 1", "#3a5596", [2000, 14000]], ["Channel 2", null, null, false],
                          ["Channel 3", null, null, false], ["Channel 4", null, null, false], ["Channel 5", null, null, false]], 0);
  },
  hud: hud([[0, 6, "Channel names"]], 16.4),
  screenPoses: { SIDE: [640, 410, 1.5] },
  screenCam: [[0, "F"], [0.6, "F"], [1.5, "SIDE"], [7.9, "SIDE"], [8.7, "F"], [13.5, "F"], [14.3, "SIDE"]],
  imagePoses: { side: [1250, 820, 1900] },
  imageCam: [[0, "side"]],
  voice: [[0.5, "v17"], [6.6, "v18"], [13.7, "v19"]],
  cues: [
    [2.0, { do: "ring", sel: "#channel_slot_list", dur: 3.4 }],
    [6.0, { do: "cursor", show: true }],
    ...PV.tap(6.6, "#channels_upload_icon", { move: 1.0 }),
    ...PV.tap(9.0, byText("dialog[open] button", "Browse"), { move: 0.8 }),
    ...PV.tap(10.8, byText(".plx-explorer-name", "channel_names.csv"), { move: 0.8 }),
    ...PV.tap(12.2, ".plx-explorer-primary", { move: 0.6 }),
  ],
});
