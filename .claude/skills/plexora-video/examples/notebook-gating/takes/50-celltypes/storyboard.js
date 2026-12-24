// Cell types from gates: skin, melanoma, the matches, Automatic, one type's rule and paper, the large view, Run.
// Narration f01-f08. State D2, every step folded
const opt = (v) => vis(`.opt[data-v="${v}"]`);
const wrap = () => [...document.querySelectorAll(".sg-wrap")].find((e) => e.offsetParent);
const rule = () => { const p = vis(".papers")(), n = [...(wrap()?.parentElement.children || [])].find((e) => p && e !== wrap() && e.contains(p)); return n || p; };
const bigDone = () => [...document.querySelectorAll("button")].filter((b) => b.textContent.trim() === "Done" && b.getBoundingClientRect().width > 0 && b.getBoundingClientRect().top < 220).pop();
PV.story({
  duration: 62.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 62.4, { from: 0.4 }),
  screenPoses: { TOOL: [560, 470, 1.45], SET: [950, 640, 1.6], MATCH: [960, 690, 1.75], HOW: [960, 660, 1.5], TREE: [1010, 480, 2.1], RULE: [1035, 655, 1.68],
                 PUR: [1240, 690, 1.6], RUN: [1080, 760, 1.5] },
  screenCam: [[0, "TOOL"], [2.2, "TOOL"], [3.1, "SET"], [7.0, "SET"], [8.0, "MATCH"], [21.4, "MATCH"], [22.4, "HOW"], [27.9, "HOW"], [28.9, "TREE"], [35.6, "TREE"],
              [36.4, "RULE"], [45.6, "RULE"], [46.6, "F"], [49.8, "F"], [50.9, "PUR"], [55.4, "PUR"], [56.3, "F"], [57.9, "F"], [58.8, "RUN"], [62.4, "RUN"]],
  voice: [[0.6, "f01"], [7.0, "f02"], [14.6, "f03"], [22.3, "f04"], [28.4, "f05"], [36.1, "f06"], [45.5, "f07"], [55.4, "f08"]],
  tracks: scrollEl(UI.main, [[24.4, 0], [24.5, () => { const m = document.querySelector(UI.main); return Math.min(279, m.scrollHeight - m.clientHeight); }]]),
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.6, UI.tool("celltypes"), { move: 0.8 }),
    [2.1, { do: "wait", until: () => !!step(TYPES)() && !!vis("#ctb-pT")(), label: "step added", max: 30 }],
    ...PV.tap(2.4, "#ctb-pT", { move: 0.7, ring: false }), ...PV.tap(3.7, opt("Skin"), { move: 0.4, ring: false }),
    ...PV.tap(4.8, "#ctb-pD", { move: 0.4, ring: false }), ...PV.tap(5.9, opt("Melanoma"), { move: 0.4, ring: false }),
    [8.2, { do: "move", to: [1180, 700], dur: 1.0 }],
    [10.6, { do: "ring", sel: () => document.querySelector("#ctb-s1h").closest(".stp"), dur: 3.2, focus: false }],
    [14.8, { do: "ring", sel: vis(".sm-ctb .stp button, .sm-ctb .stp .pick, .sm-ctb .stp [role=combobox]", /^CD20$/), dur: 3.0, focus: false }],
    [15.0, { do: "move", to: vis(".sm-ctb .stp button, .sm-ctb .stp .pick, .sm-ctb .stp [role=combobox]", /^CD20$/), dur: 0.9 }],
    ...PV.tap(18.9, "#ctb-mpOk", { move: 0.9 }),
    ...PV.tap(22.6, "#ctb-rAuto", { move: 0.9 }),
    [24.6, { do: "move", to: [1250, 760], dur: 1.0 }],
    [30.0, { do: "ring", sel: UI.node("Immune"), dur: 1.1, focus: false }], [29.6, { do: "move", to: UI.node("Immune"), dur: 0.6 }],
    [31.1, { do: "ring", sel: UI.node("T cell"), dur: 1.1, focus: false }], [30.7, { do: "move", to: UI.node("T cell"), dur: 0.6 }],
    [32.2, { do: "ring", sel: UI.node("CD4 T cell"), dur: 1.4, focus: false }], [31.8, { do: "move", to: UI.node("CD4 T cell"), dur: 0.6 }],
    ...PV.tap(36.2, UI.node("Treg"), { move: 0.7, ring: false }),
    [38.8, { do: "ring", sel: rule, dur: 2.8, focus: false }],
    ...PV.tap(41.9, vis(".papers"), { move: 0.7, ring: false }),
    ...PV.tap(45.5, vis('[data-z="full"]'), { move: 0.8 }),
    [47.4, { do: "move", to: [560, 860], dur: 0.9 }],
    [51.4, { do: "ring", sel: UI.node("Proliferating (cycling) cell", true), dur: 1.0, focus: false }],
    [52.6, { do: "ring", sel: UI.node("Exhausted CD8", true), dur: 2.4, focus: false }],
    ...PV.tap(56.6, bigDone, { move: 0.8 }),
    ...PV.tap(59.4, UI.run, { move: 0.8 }),
  ],
});
