// Isolated, then Crowded: both kept. Narration f01-f02.
const LONE = [39000, 17500, 3000], ALL = [22690, 30000, 52000];
PV.story({
  duration: 19.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 19.0, 0.2),
  async setup() { await openReview("isolated", { image: "Sample_5", channels: [
      { name: "01_Nucleus_Hoechst", color: "#3d7bff", lo: 700, hi: 9000 },
      { name: "03_CD45_ArgoFluor520", color: "#2ee86b", lo: 700, hi: 9000 }] }); },
  screenPoses: { DEC: [972, 450, 1.45], MAP: [880, 640, 1.55] },
  screenCam: [[0, "F"], [0.4, "F"], [1.3, "DEC"], [2.6, "DEC"], [3.5, "MAP"], [8.0, "MAP"], [8.9, "DEC"], [18.0, "DEC"], [18.8, "F"], [19.0, "F"]],
  voice: [[0.4, "f01"], [12.2, "f02"]],
  tracks(s) { this.scroll(s); this.fly(s); },
  scroll: scrollEl(UI.main, [[0, 0], [2.6, scrollTo(UI.map, 290)], [8.0, 0], [11.4, 0]]),
  fly: mapCam([[0, ALL], [3.4, ALL], [6.4, LONE]]),
  cues: [
    [0.2, { do: "cursor", show: true }],
    [3.0, { do: "move", to: [1330, 900], dur: 0.8 }],
    ...PV.tap(8.8, UI.keep, { move: 0.9 }),
    ...PV.tap(10.6, UI.next, { move: 0.8 }),
    ...PV.tap(16.2, UI.keep, { move: 0.9 }),
  ],
});
