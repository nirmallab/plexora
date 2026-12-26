// Compare groups on the distance, MMR, the pairs chosen first, as measured. Narration g01 g02 g03. State D1
TOOL = COMP;
const list = scrollEl(".sm-tools", [[0, 0], [0.05, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.6);
const page = scrollEl(UI.main, [[0, null], [4.9, scrollTo(step(COMP), 140)]], 0.9);
const pickIn = (label) => () => { const l = [...step(COMP)().querySelectorAll(".sm-form-label")].find((e) => e.offsetParent && e.textContent.trim() === label), y = l.getBoundingClientRect(); return [...step(COMP)().querySelectorAll("button")].filter((e) => e.offsetParent && /^Choose$/.test(e.textContent.trim())).find((e) => Math.abs(e.getBoundingClientRect().top + e.getBoundingClientRect().height / 2 - y.top - y.height / 2) < 16); };
PV.story({
  duration: 37.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 37.4),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 340, 1.55], PICK: [950, 440, 1.55] },
  screenCam: [[0, "LIST"], [4.8, "LIST"], [5.8, "FORM"], [15.6, "FORM"], [16.8, "PICK"], [37.4, "PICK"]],
  voice: [[0.5, "g01"], [13.8, "g02"], [28.6, "g03"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(3.0, UI.tool("compare"), { move: 1.0 }),
    [4.8, { do: "wait", until: () => !!within(COMP, "button", /^A spatial result$/)(), label: "step added", max: 30 }],
    ...PV.tap(6.3, within(COMP, "button", /^A spatial result$/), { move: 0.7 }),
    [7.6, { do: "ring", sel: UI.row(COMP, "Spatial step"), dur: 1.2, focus: false }],
    ...PV.tap(9.0, UI.pick("Compare"), { move: 0.6 }), ...PV.tap(10.2, UI.opt("MMR"), { move: 0.5, ring: false }),
    ...PV.tap(11.9, within(COMP, "button", /^Confirm$/), { move: 0.8 }),
    [16.4, { do: "ring", sel: UI.row(COMP, "Between"), dur: 1.6, focus: false }],
    ...PV.tap(18.8, pickIn("Between"), { move: 0.7 }), ...PV.tap(20.0, UI.choice("Epithelial"), { move: 0.5, ring: false }), ...PV.tap(20.9, vis(".sm-ui-picker .sm-ui-pop-x"), { move: 0.4, ring: false }),
    ...PV.tap(21.8, pickIn("And"), { move: 0.5 }),
    ...PV.tap(22.8, UI.choice("CD4 T cell"), { move: 0.4, ring: false }), ...PV.tap(23.4, UI.choice("CD8 T cell"), { move: 0.3, ring: false }), ...PV.tap(24.0, UI.choice("T cell"), { move: 0.3, ring: false }), ...PV.tap(24.6, UI.choice("Treg"), { move: 0.3, ring: false }), ...PV.tap(25.2, UI.choice("Macrophage"), { move: 0.3, ring: false }),
    ...PV.tap(26.4, vis(".sm-ui-picker .sm-ui-pop-x"), { move: 0.5, ring: false }),
    [28.9, { do: "ring", sel: UI.row(COMP, "Distance"), dur: 1.6, focus: false }],
    ...PV.tap(30.4, within(COMP, "button", /^As measured$/), { move: 0.8 }),
    ...PV.tap(34.6, within(COMP, "button", /^Compare groups$/), { move: 0.9 }),
  ],
});
