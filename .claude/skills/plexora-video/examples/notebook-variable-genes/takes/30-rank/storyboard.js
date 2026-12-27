// The ranking: a row a gene, a dot a patient, the controls' line; 265 genes; then PIGR. Narration c01 c02 c03. State K1
PV.story({
  duration: 31.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 31.4),
  screenPoses: { RES: [950, 400, 1.45], ROWS: [860, 330, 1.75], SAID: [950, 700, 1.6] },
  screenCam: [[0, "RES"], [3.4, "RES"], [4.6, "ROWS"], [12.0, "ROWS"], [13.2, "SAID"], [22.8, "SAID"], [24.0, "ROWS"], [31.4, "ROWS"]],
  voice: [[0.5, "c01"], [12.4, "c02"], [23.7, "c03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 700], dur: 0.05 }],
    [2.0, { do: "ring", sel: UI.zone("top", -0.14, 0.03, 1, 0.18), dur: 1.8, focus: false }], [4.6, { do: "ring", sel: UI.line(GENES, "IGHA1", 0.75), dur: 2.0, focus: false }],
    [6.7, { do: "ring", sel: UI.near("med", 0.488, "IGHA1", 13, 13), dur: 1.4, focus: false }], [8.6, { do: "ring", sel: UI.zone("ctl", 0.045, -0.04, 0.115, 1.0), dur: 3.0, focus: false }],
    [14.4, { do: "ring", sel: UI.text(GENES, /^Strongest patterns: .*adjusted p < 0.05\).$/), dur: 6.0, focus: false }],
    [24.0, { do: "ring", sel: UI.zone("ab", -0.14, 0.03, 1, 0.13), dur: 1.9, focus: false }],
    ...PV.tap(27.2, UI.dot("PIGR", 0.419), { move: 0.9, ring: false }), ...PV.tap(29.4, UI.menu(/^See PIGR in tissue$/), { move: 0.7 }),
  ],
});
