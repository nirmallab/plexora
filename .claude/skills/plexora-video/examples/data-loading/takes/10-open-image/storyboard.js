// Step 2: open ONE image. The step card, then: home card (File is its default
// kind) -> Browse -> Plexora's explorer (opens in the demo folder, stubs.mjs)
// -> double-click Sample_01 -> Sample_01.ome.tif -> Open. Open goes to the
// viewer (another page), so its press is the last beat; prep.mjs open-image
// then does it for real. Narration v06, v07a-c, each on its click.
// UI it depends on: #quick_view_go, .plx-explorer-name, .plx-explorer-primary.
const name = (n) => () => [...document.querySelectorAll(".plx-explorer-name")].find((e) => e.textContent.trim() === n);
PV.story({
  duration: 9.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  stepCards: [[0, 2.3, "Step 2", "Open an image"]],
  screenPoses: { DLG: [960, 545, 1.45] },
  screenCam: [[0, "F"], [3.6, "F"], [4.4, "DLG"]],
  voice: [[0.3, "v06"], [2.4, "v07a"], [4.4, "v07b"], [7.1, "v07c"]],
  cues: [
    [2.1, { do: "cursor", show: true }],
    ...PV.tap(2.2, "#quick_view_go", { move: 0.9 }),
    ...PV.tap(3.8, name("Sample_01"), { move: 0.9, count: 2 }),
    ...PV.tap(5.5, name("Sample_01.ome.tif"), { move: 0.8 }),
    ...PV.tap(7.0, ".plx-explorer-primary", { move: 0.8, press: true }),
  ],
});
