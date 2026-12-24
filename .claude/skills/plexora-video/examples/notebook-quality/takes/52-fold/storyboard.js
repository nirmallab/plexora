// Tissue fold: the wedge on the image, Exclude, then the dense T cells it leaves alone. Narration e04-e06.
const WEDGE = [7820, 51730, 900], TCELLS = [10584, 18424, 900], ALL = [22690, 30000, 52000];
PV.story({
  duration: 21.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 21.0, 0.2),
  async setup() {
    await openReview("fold", { image: "Sample_5", channels: [
      { name: "01_Nucleus_Hoechst", color: "#3d7bff", lo: 700, hi: 9000 },
      { name: "02_AF1", color: "#ffbe46", lo: 1200, hi: 9000 },
      { name: "05_CD3e_ArgoFluor548", color: "#ff3b3b", lo: 700, hi: 7000 }] });
  },
  screenPoses: { DEC: [972, 450, 1.45], MAP: [880, 640, 1.55] },
  screenCam: [[0, "DEC"], [1.8, "DEC"], [2.7, "MAP"], [7.6, "MAP"], [8.4, "DEC"], [11.6, "DEC"], [12.4, "MAP"], [21.0, "MAP"]],
  voice: [[0.4, "e04"], [6.9, "e05"], [12.4, "e06"]],
  captions: [[4.6, 7.4, "The fold"], [15.4, 20.4, "T cells: none flagged"]],
  tracks(s) { this.scroll(s); this.fly(s); },
  scroll: scrollEl(UI.main, [[0, 0], [1.8, scrollTo(UI.map, 290)], [7.7, 0], [11.7, scrollTo(UI.map, 290)]]),
  fly: mapCam([[0, ALL], [2.6, ALL], [5.0, WEDGE], [12.0, WEDGE], [15.4, TCELLS, 1.6]]),
  cues: [
    [0.2, { do: "cursor", show: true }],
    [0.6, { do: "ring", sel: ".sm-qr-dc-q", dur: 1.6, focus: false }],
    [2.6, { do: "move", to: [1330, 900], dur: 0.8 }],
    ...PV.tap(8.5, UI.exclude, { move: 1.0 }),
    [11.8, { do: "move", to: [1330, 900], dur: 0.8 }],
  ],
});
