// Related clusters: the tree, its cut, and one group put right by hand. Narration t01-t06. State V
const ready = () => !!document.querySelector(".sm-related-gcards");
const opt = (n) => () => [...document.querySelectorAll(".sm-ui-opt-name")].find((e) => e.offsetParent && e.textContent.trim().startsWith(n + " "));
const nameOf = (id) => () => UI.card(id)()?.querySelector(".sm-related-name-input");
PV.story({
  duration: 66.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 66.0),
  screenPoses: { VIO: [950, 480, 1.4], SIDE: [1360, 480, 1.7], TREE: [950, 600, 1.3], ROWS: [860, 640, 1.75], CUT: [830, 520, 1.6], CARDS: [950, 480, 1.72], MIXED: [745, 480, 2.35], ADD: [1080, 540, 1.5], TRAY: [950, 560, 1.72] },
  screenCam: [[0, "VIO"], [1.0, "VIO"], [2.2, "SIDE"], [4.5, "SIDE"], [5.6, "TREE"], [10.6, "TREE"], [11.7, "CUT"], [18.8, "CUT"], [20.0, "CARDS"], [22.2, "CARDS"], [23.4, "MIXED"], [38.8, "MIXED"], [39.9, "CARDS"], [44.6, "CARDS"], [45.6, "ADD"], [48.2, "ADD"], [49.2, "CARDS"], [53.2, "CARDS"], [54.2, "TRAY"], [66.0, "TRAY"]],
  voice: [[0.5, "t01"], [10.4, "t02"], [18.8, "t03"], [33.0, "t04"], [40.2, "t05"], [53.0, "t06"]],
  tracks: scrollEl(UI.main, [[0, 256], [18.9, scrollTo(".sm-related-gcards", 230)], [53.0, scrollTo(".sm-related-tray", 520)]], 1.2),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 760], dur: 0.05 }],
    ...PV.tap(2.2, UI.view("Related clusters"), { move: 1.0 }),
    [4.4, { do: "wait", until: ready, label: "related clusters", max: 60 }],
    [4.6, { do: "move", to: [1505, 640], dur: 1.0 }],
    [10.6, { do: "ring", sel: ".sm-related-cut .sm-related-slider", dur: 7.8, focus: false }],
    ...PV.tap(11.4, UI.cut(12), { move: 0.9, ring: false }),
    ...PV.tap(14.0, UI.cut(38), { move: 0.9, ring: false }),
    ...PV.tap(16.4, UI.cut(23), { move: 0.8, ring: false }),
    [18.6, { do: "move", to: [1505, 640], dur: 1.0 }],
    [23.4, { do: "ring", sel: UI.card(25), dur: 9.0, focus: false }],
    ...PV.tap(33.4, UI.chipX(25), { move: 0.9, ring: false }),
    ...PV.tap(35.4, UI.chipX(30), { move: 0.6, ring: false }),
    ...PV.tap(36.9, UI.chipX(26), { move: 0.6, ring: false }),
    [38.6, { do: "move", to: [1505, 560], dur: 0.8 }],
    [41.8, { do: "ring", sel: UI.card(37), dur: 4.0, focus: false }],
    ...PV.tap(45.6, () => UI.card(37)()?.querySelector(".sm-related-add"), { move: 0.9, ring: false }),
    ...PV.tap(47.3, opt(24), { move: 0.6, ring: false }),
    ...PV.tap(49.0, UI.chipX(29), { move: 0.7, ring: false }),
    ...PV.tap(50.7, nameOf(37), { move: 0.6, ring: false }),
    [51.6, { do: "key", key: "Meta+A" }], [51.8, { do: "type", text: "Macrophage", cps: 14 }],
    [52.8, { do: "move", to: [1505, 640], dur: 0.8 }],
    [56.4, { do: "ring", sel: UI.chip(44), dur: 8.8, focus: false }],
  ],
});
