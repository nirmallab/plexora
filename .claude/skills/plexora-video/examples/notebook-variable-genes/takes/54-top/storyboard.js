// KRT20 on the same image: only the top of each crypt. Narration e05. State K2, off film: PIGR, close
const ready = drive(...showGene("Healthy_B", "PIGR"), pressed(UI.seg(/^Filled$/)), closer(4, 0.62, 0.12), () => true, () => true, () => true);
PV.story({
  duration: 16.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 16.6, { from: -1 }),
  screenPoses: { ALL: [1130, 480, 1.3], IMG: [860, 440, 1.6] },
  screenCam: [[0, "ALL"], [3.4, "ALL"], [4.6, "IMG"], [16.6, "IMG"]],
  voice: [[2.6, "e05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "PIGR", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...PV.tap(0.3, UI.side("Gene"), { move: 0.6 }), [1.3, { do: "type", text: "KRT20", cps: 12 }], ...PV.tap(2.0, UI.opt("KRT20"), { move: 0.4, ring: false }),
    [2.9, { do: "wait", until: () => /KRT20/.test(UI.side("Gene")()?.textContent || "") && imageUp(GENES)(), label: "KRT20", max: 90 }], [3.1, { do: "move", to: [1240, 900], dur: 0.7 }],
  ],
});
