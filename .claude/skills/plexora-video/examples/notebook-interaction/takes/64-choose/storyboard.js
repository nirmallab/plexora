// Fewer questions, named first: Epithelial, and the T cells and macrophages. Narration g04. State J2
TOOL = COMP;
const pickIn = (label) => () => { const l = [...step(COMP)().querySelectorAll(".sm-form-label")].find((e) => e.offsetParent && e.textContent.trim() === label), y = l.getBoundingClientRect(); return [...step(COMP)().querySelectorAll("button")].filter((e) => e.offsetParent && /^Choose$/.test(e.textContent.trim())).find((e) => Math.abs(e.getBoundingClientRect().top + e.getBoundingClientRect().height / 2 - y.top - y.height / 2) < 16); };
PV.story({
  duration: 21.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 21.4, { from: -1 }),
  screenPoses: { FORM: [950, 340, 1.55], PICK: [950, 440, 1.55] },
  screenCam: [[0, "FORM"], [7.0, "FORM"], [8.0, "PICK"], [18.6, "PICK"], [21.4, "PICK"]],
  voice: [[0.5, "g04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 140)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => { const b = UI.gear(); return !!b && press(b); }, () => !!UI.row(COMP, "Between")(), () => { document.querySelector(UI.main).scrollTop = scrollTo(step(COMP), 140)(); return true; }, () => true), label: "the settings", max: 60 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1340, 620], dur: 0.05 }],
    [1.4, { do: "ring", sel: UI.row(COMP, "Between"), dur: 3.0, focus: false }],
    ...PV.tap(5.6, pickIn("Between"), { move: 0.9 }), ...PV.tap(7.2, UI.choice("Epithelial"), { move: 0.7, ring: false }), ...PV.tap(8.5, vis(".sm-ui-picker .sm-ui-pop-x"), { move: 0.5, ring: false }),
    ...PV.tap(9.6, pickIn("And"), { move: 0.6 }),
    ...PV.tap(10.9, UI.choice("CD4 T cell"), { move: 0.5, ring: false }), ...PV.tap(11.8, UI.choice("CD8 T cell"), { move: 0.4, ring: false }), ...PV.tap(12.7, UI.choice("T cell"), { move: 0.4, ring: false }), ...PV.tap(13.6, UI.choice("Treg"), { move: 0.4, ring: false }), ...PV.tap(14.5, UI.choice("Macrophage"), { move: 0.4, ring: false }),
    ...PV.tap(15.8, vis(".sm-ui-picker .sm-ui-pop-x"), { move: 0.6, ring: false }),
    ...PV.tap(18.0, within(COMP, "button", /^Run as v2$/), { move: 1.0 }),
  ],
});
