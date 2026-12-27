// View data, from the notebook: the Overview, and a label column opened. Narration b01 b02 b03. State A
PV.story({
  duration: 36.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 36.4),
  screenPoses: { ALL: [960, 540, 1.0], TOP: [960, 330, 1.7], HEAD: [570, 330, 1.7], FACTS: [960, 390, 1.55], LABELS: [960, 560, 1.55] },
  screenCam: [[0, "ALL"], [1.0, "ALL"], [2.0, "TOP"], [3.6, "TOP"], [4.5, "HEAD"], [9.4, "HEAD"], [10.5, "FACTS"], [25.0, "FACTS"], [26.0, "LABELS"], [36.4, "LABELS"]],
  voice: [[0.5, "b01"], [10.0, "b02"], [25.2, "b03"]],
  tracks: scrollEl(".sm-dv-tabs-body", [[0, 0], [25.0, 720]], 1.0),
  cues: [
    START, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1250, 620], dur: 0.05 }],
    ...at(3.2, UI.open, 0.9, () => !!UI.label("celltypes")(), "the Overview"), move(4.2, [1000, 640], 0.8),
    ring(5.0, vis(".sm-sheet-head *", /^Read-only$/), 2.6),
    ring(12.2, UI.fact(0), 1.1), ring(13.5, UI.fact(1), 1.0), ring(14.8, UI.fact(2), 1.2),
    ring(16.1, vis(".sm-dvo-card h3"), 1.6), ring(18.2, vis(".sm-dvo-bars > *"), 1.5),
    ...at(20.0, vis(".sm-dvo-more"), 0.7), [20.3, { do: "call", fn: () => { const b = document.querySelector(".sm-dvo-bars"); if (b) b.scrollTop = b.scrollHeight; } }], ring(20.6, last(".sm-dvo-bars > *"), 1.9), move(20.7, [1240, 700], 0.6),
    ring(27.2, UI.label("celltypes"), 2.4), ring(29.8, UI.maker("celltypes"), 2.0),
    ...at(33.0, UI.label("celltypes"), 0.8, () => !!vis(".sm-dvo *", /^Epithelial$/)(), "the counts"), move(33.6, [1500, 860], 0.6),
  ],
});
