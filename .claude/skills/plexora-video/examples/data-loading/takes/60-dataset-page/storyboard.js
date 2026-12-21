// Step 4, end: the dataset's Samples page, one card per image; open Sample_01.
// The card opens another page, so its press is the last beat.
// UI it depends on: a.project-card-link (href /Sample_0N).
const card = (n) => () => document.querySelector(`a.project-card-link[href$="/${n}"]`);
PV.story({
  duration: 2.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  screenPoses: { CARDS: [700, 560, 1.6] },
  screenCam: [[0, "CARDS"]],
  cues: [
    [0.1, { do: "cursor", show: true }],
    ...PV.tap(1.0, card("Sample_01"), { move: 1.0, press: true }),
  ],
});
