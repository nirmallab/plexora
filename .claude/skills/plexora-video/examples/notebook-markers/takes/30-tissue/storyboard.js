// EPCAM pressed: the gene on the tissue; a healthy person, close; then only cluster 8, in the same place. Narration d01 d02. State M
const page = scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]), near = wheelIn(7.4, 2.8, 4, 0.62, 0.12);
const lit = (re) => () => re.test(step(GENES)().innerText) && imageUp(GENES)();
PV.story({
  duration: 28.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 28.2),
  screenPoses: { EIGHT: [760, 500, 2.1], ALL: [1130, 480, 1.3], IMG: [860, 440, 1.6] },
  screenCam: [[0, "EIGHT"], [2.7, "EIGHT"], [3.7, "ALL"], [7.2, "ALL"], [8.4, "IMG"], [18.2, "IMG"], [19.2, "ALL"], [23.7, "ALL"], [24.8, "IMG"], [28.2, "IMG"]],
  voice: [[0.5, "d01"], [12.0, "d02"]],
  tracks(s) { page(s); near(s); },
  cues: [
    [0.02, { do: "wait", until: bars, label: "the bars", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1000, 760], dur: 0.05 }],
    ...hit(2.5, UI.gene(8, "EPCAM"), { move: 0.9 }), [2.54, { do: "wait", until: () => imageUp(GENES)() && !!UI.side("Image")() && !!UI.seg(/^Filled$/)(), label: "EPCAM on the tissue", max: 240 }],
    ...hit(5.4, UI.side("Image"), { move: 0.9 }), ...hit(6.4, UI.opt("Healthy_B"), { move: 0.5, ring: false }),
    [6.45, { do: "wait", until: () => imageUp(GENES)() && /Healthy_B/.test(UI.side("Image")()?.textContent || ""), label: "Healthy_B", max: 240 }], [7.0, { do: "move", to: [1240, 900], dur: 0.7 }],
    ...hit(20.2, UI.seg(/^Groups$/), { move: 0.9 }), [20.8, { do: "wait", until: () => !!UI.cluster(8)() && imageUp(GENES)(), label: "the clusters", max: 120 }],
    ...hit(23.0, UI.cluster(8), { move: 0.9, mod: "Alt" }), [23.5, { do: "move", to: [1240, 900], dur: 0.8 }],
  ],
});
