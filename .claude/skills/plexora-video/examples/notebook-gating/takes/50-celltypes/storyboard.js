// Cell types from gates: colon, colorectal cancer, the matches, the three routes. The ready-made tree and one type's
// rule and paper; then Custom, from that tree, with a subtype for dividing tumor cells; the library; Run.
// Narration f01-f10. State E, every step folded
const opt = (v) => vis(`.opt[data-v="${v}"]`);
const btn = (t) => vis(".sm-ctb button", t);
const card = (id) => vis(`#ctb-r${id}`);
const rule = () => vis(".papers")()?.parentElement;
const tab = () => [...document.querySelectorAll("#ctb-sTabs button")].find((b) => b.textContent.trim() === "Library");
PV.story({
  duration: 78.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  // the builder has its own panels in both corners: the chapter shows until it opens
  hud: { ...hud(5, 78.6, { from: 0.4 }), to: 50.6 },
  screenPoses: { TOOL: [560, 470, 1.45], SET: [950, 640, 1.6], HOW: [960, 640, 1.55], TREE: [985, 790, 1.85],
                 DLG: [1000, 640, 1.6], BUILD: [1000, 610, 1.15], TYPE: [970, 800, 1.6], LIB: [1560, 370, 1.65], RUN: [1080, 760, 1.5] },
  screenCam: [[0, "TOOL"], [2.2, "TOOL"], [3.1, "SET"], [15.0, "SET"], [16.0, "HOW"], [26.0, "HOW"], [27.2, "TREE"], [47.4, "TREE"],
              [48.4, "HOW"], [50.6, "HOW"], [51.3, "DLG"], [54.4, "DLG"], [55.4, "BUILD"], [59.0, "BUILD"], [59.9, "TYPE"], [63.2, "TYPE"], [64.0, "BUILD"], [65.2, "BUILD"], [66.2, "LIB"], [71.6, "LIB"], [72.6, "F"], [73.8, "F"], [74.8, "RUN"], [78.6, "RUN"]],
  voice: [[0.6, "f01"], [7.2, "f02"], [15.2, "f03"], [25.4, "f04"], [29.8, "f05"], [37.6, "f06"], [46.9, "f07"], [55.0, "f08"], [65.7, "f09"], [71.4, "f10"]],
  tracks: scrollEl(UI.main, [[0, 0], [73.4, () => { const m = document.querySelector(UI.main); return m.scrollHeight - m.clientHeight; }]]),
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.6, UI.tool("celltypes"), { move: 0.8 }),
    [2.1, { do: "wait", until: () => !!step(TYPES)() && !!vis("#ctb-pT")(), label: "step added", max: 30 }],
    ...PV.tap(2.4, "#ctb-pT", { move: 0.7, ring: false }), ...PV.tap(3.7, opt("Colon"), { move: 0.4, ring: false }),
    ...PV.tap(4.8, "#ctb-pD", { move: 0.4, ring: false }), ...PV.tap(5.9, opt("Colorectal cancer"), { move: 0.4, ring: false }),
    ...PV.tap(7.6, "#ctb-s1h", { move: 0.8 }),
    ...PV.tap(9.4, btn(/^16 matched/), { move: 0.6 }),
    ...PV.tap(12.8, "#ctb-s1h", { move: 0.9 }),
    [15.0, { do: "move", to: [960, 860], dur: 0.9 }],
    [18.8, { do: "ring", sel: card("Auto"), dur: 1.7, focus: false }],
    [20.7, { do: "ring", sel: card("Custom"), dur: 3.8, focus: false }],
    ...PV.tap(25.2, card("Auto"), { move: 0.9, ring: false }),
    [27.4, { do: "move", to: [1250, 850], dur: 0.9 }],
    [31.4, { do: "ring", sel: UI.node("Immune"), dur: 1.0, focus: false }], [31.0, { do: "move", to: UI.node("Immune"), dur: 0.6 }],
    [32.6, { do: "ring", sel: UI.node("T cell"), dur: 1.0, focus: false }], [32.2, { do: "move", to: UI.node("T cell"), dur: 0.6 }],
    [33.8, { do: "ring", sel: UI.node("CD4 T cell"), dur: 1.6, focus: false }], [33.4, { do: "move", to: UI.node("CD4 T cell"), dur: 0.6 }],
    ...PV.tap(37.8, UI.node("Treg"), { move: 0.7, ring: false }),
    [40.6, { do: "ring", sel: rule, dur: 2.6, focus: false }],
    ...PV.tap(43.4, vis(".papers"), { move: 0.7, ring: false }),
    ...PV.tap(47.0, btn(/^Back$/), { move: 0.8 }),
    ...PV.tap(49.0, card("Custom"), { move: 0.8, ring: false }),
    [51.4, { do: "ring", sel: "#ctb-chEmpty", dur: 1.0, focus: false }],
    ...PV.tap(52.7, "#ctb-chCust", { move: 0.8 }),
    ...PV.tap(56.4, UI.node("Epithelial", true), { move: 0.9, ring: false }),
    ...PV.tap(58.2, vis("#ctb-composer button", "Add subtype"), { move: 0.8 }),
    [59.8, { do: "call", fn: () => document.querySelector("#ctb-cIn").focus() }],
    [60.6, { do: "type", text: "Proliferating tumor: Ki67+", cps: 12 }],
    [63.6, { do: "key", key: "Enter" }],
    ...PV.tap(64.8, "#ctb-bSide", { move: 0.8 }),
    ...PV.tap(66.4, tab, { move: 0.5, ring: false }),
    ...PV.tap(67.5, "#ctb-libName", { move: 0.5, ring: false }),
    [68.5, { do: "type", text: "Colorectal cancer", cps: 14 }],
    ...PV.tap(69.9, "#ctb-libSave", { move: 0.5 }),
    ...PV.tap(72.0, "#ctb-bClose", { move: 0.8 }),
    ...PV.tap(75.4, UI.run, { move: 0.9 }),
  ],
});
