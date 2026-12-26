// Hotspots: where it is, the cell types, all at once, the tumor held in place, the radius, each patient once, run. Narration b01-b06. State A
const done = () => { const c = step(HOT)(); return !!c && [...c.querySelectorAll("canvas")].some((e) => e.offsetParent && e.width > 300) && !/Drawing|Reading/.test(c.innerText) && !!within(HOT, "button", /^Rerun$/)(); };
const list = scrollEl(".sm-tools", [[0, 0], [0.1, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.8);
const page = scrollEl(UI.main, [[0, null], [5.9, scrollTo(step(HOT), 140)], [53.3, scrollTo(step(HOT), 110)]], [0.9, 0.03]);
const at = (l) => pickIn(HOT, l), pick = (t, name) => PV.tap(t, UI.choice(name), { move: 0.5, ring: false });
PV.story({
  duration: 57.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 57.6),
  screenPoses: { LIST: [487, 760, 1.97], LIB: [960, 540, 1.12], CARD: [1160, 330, 1.7], FORM: [950, 360, 1.55], RES: [950, 440, 1.4] },
  screenCam: [[0, "LIST"], [2.4, "LIST"], [3.2, "LIB"], [3.5, "LIB"], [4.3, "CARD"], [5.6, "CARD"], [6.7, "FORM"], [53.2, "FORM"], [53.4, "RES"], [57.6, "RES"]],
  voice: [[0.5, "b01"], [6.6, "b02"], [19.3, "b03"], [24.0, "b04"], [34.2, "b05"], [41.9, "b06"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(1.2, vis(".sm-tools button, .sm-tools a, .sm-tools [role=button]", /^Advanced analysis/), { move: 0.9 }),
    ...PV.tap(4.0, vis('button[aria-label="Add Hotspots"]'), { move: 0.9 }),
    [5.5, { do: "wait", until: () => !!step(HOT)() && !!at("Cell types")(), label: "step added", max: 60 }],
    ...PV.tap(7.6, at("Cell types"), { move: 0.7 }),
    ...pick(9.6, "CD8 T cell"), ...pick(10.7, "Macrophage"), ...pick(11.9, "Endothelial"), ...PV.tap(14.0, UI.close, { move: 0.5, ring: false }),
    [15.6, { do: "ring", sel: UI.row(HOT, "Cell types"), dur: 3.2, focus: false }],
    [19.6, { do: "ring", sel: UI.row(HOT, "Hot at once"), dur: 3.8, focus: false }],
    [24.2, { do: "ring", sel: UI.row(HOT, "Held in place"), dur: 2.6, focus: false }],
    ...PV.tap(27.0, at("Held in place"), { move: 0.7 }), ...pick(29.0, "Epithelial"), ...PV.tap(30.4, UI.close, { move: 0.5, ring: false }),
    [31.8, { do: "ring", sel: UI.row(HOT, "Held in place"), dur: 2.0, focus: false }],
    ...PV.tap(34.6, UI.number(HOT, "Radius"), { move: 0.7 }), [35.8, { do: "call", fn: setField(UI.number(HOT, "Radius")) }], [36.0, { do: "type", text: "100", cps: 5 }],
    [37.4, { do: "move", to: [1340, 700], dur: 0.7 }], [38.2, { do: "ring", sel: UI.row(HOT, "Radius"), dur: 3.0, focus: false }],
    ...PV.tap(41.8, UI.more, { move: 0.7 }), [43.4, { do: "wait", until: () => !!UI.pick("Count each")(), label: "more settings", max: 30 }],
    ...PV.tap(43.5, UI.pick("Count each"), { move: 0.6 }), ...PV.tap(45.0, UI.opt("patient"), { move: 0.5, ring: false }),
    ...PV.tap(47.4, within(HOT, "button", /^Find hotspots$/), { move: 0.9 }), [49.4, { do: "move", to: [1340, 900], dur: 0.8 }],
    [53.2, { do: "wait", until: done, label: "hotspots", max: 400 }],
  ],
});
