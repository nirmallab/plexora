// Eight, each with its own name; how many patients each is in; the names used. Narration g04 g05 g06. State N1
const names = () => !!step(NAME)() && !!field("Epithelial")();
const field = (v) => () => [...(step(NAME)()?.querySelectorAll("input") || [])].filter((e) => e.offsetParent).find((e) => e.value === v);
const saved = () => !!step(NAME)()?.querySelector(".js-plotly-plot .main-svg");
PV.story({
  duration: 27.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 27.2),
  screenPoses: { RES: [830, 560, 1.18], MAT: [840, 330, 1.6], TAB: [900, 420, 1.7], FORM: [940, 500, 1.6] },
  screenCam: [[0, "RES"], [0.4, "RES"], [1.6, "MAT"], [6.6, "MAT"], [7.8, "TAB"], [17.5, "TAB"], [17.6, "FORM"], [27.2, "FORM"]],
  voice: [[0.4, "g04"], [7.0, "g05"], [16.4, "g06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NICHE), 110)], [6.7, scrollTo(UI.text(NICHE, /^Each neighborhood across images$/), 180)], [17.52, scrollTo(step(NAME), 165)]], [1.0, 0.03]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1190, 860], dur: 0.05 }],
    [3.2, { do: "ring", sel: UI.box(NICHE, "domain_1", "CD4 T cell"), dur: 3.0, focus: false }],
    [7.8, { do: "ring", sel: UI.span("pv-img", UI.ncell("Macrophage", 4), UI.ncell("B cell + CD4 T cell", 4)), dur: 2.6, focus: false }],
    [10.6, { do: "ring", sel: UI.nrow("Epithelial"), dur: 1.9, focus: false }], [12.8, { do: "ring", sel: UI.nrow("B cell + CD4 T cell"), dur: 2.8, focus: false }],
    ...PV.tap(16.2, vis("button", /^Use these names$/), { move: 0.9, ring: false }), [16.8, { do: "ring", sel: vis("button", /^Use these names$/), dur: 0.6, focus: false }],
    [17.5, { do: "wait", until: names, label: "Name groups", max: 60 }],
    [19.0, { do: "move", to: field("Epithelial"), dur: 1.0 }], [20.6, { do: "click" }], [20.8, { do: "call", fn: () => { const e = field("Epithelial")(); e.focus(); e.select(); } }], [21.1, { do: "type", text: "Tumor", cps: 9 }], [22.0, { do: "key", key: "Enter" }],
    ...PV.tap(23.2, vis("button", /^Save names$/), { move: 1.0 }),
    [25.4, { do: "wait", until: saved, label: "saving names", max: 120 }],
  ],
});
