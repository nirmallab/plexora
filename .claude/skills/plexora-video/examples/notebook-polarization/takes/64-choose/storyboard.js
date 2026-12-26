// One question, named first. Narration g03. State K3
TOOL = COMP;
const pickIn = (label) => () => { const l = [...step(COMP)().querySelectorAll(".sm-form-label")].find((e) => e.offsetParent && e.textContent.trim() === label), y = l.getBoundingClientRect(); return [...step(COMP)().querySelectorAll("button")].filter((e) => e.offsetParent && /^Choose$/.test(e.textContent.trim())).find((e) => Math.abs(e.getBoundingClientRect().top + e.getBoundingClientRect().height / 2 - y.top - y.height / 2) < 16); };
const one = (t, label, name) => [...PV.tap(t, pickIn(label), { move: 0.4 }), ...PV.tap(t + 0.8, UI.choice(name), { move: 0.35, ring: false }), ...PV.tap(t + 1.5, vis(".sm-ui-picker .sm-ui-pop-x"), { move: 0.3, ring: false })];
PV.story({
  duration: 13.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 13.0, { from: -1 }),
  screenPoses: { FORM: [950, 340, 1.55], PICK: [950, 440, 1.55] },
  screenCam: [[0, "FORM"], [1.0, "FORM"], [2.0, "PICK"], [13.0, "PICK"]],
  voice: [[0.5, "g03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 140)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => { const b = UI.gear(); return !!b && press(b); }, () => !!UI.row(COMP, "Marker")(), () => { document.querySelector(UI.main).scrollTop = scrollTo(step(COMP), 140)(); return true; }, () => true), label: "the settings", max: 60 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1340, 620], dur: 0.05 }],
    ...one(2.0, "Marker", "PD-1"), ...one(4.4, "Toward", "PD-L1"), ...one(6.6, "In cells", "All cells"),
    ...PV.tap(10.4, within(COMP, "button", /^Run as v2$/), { move: 1.0 }),
  ],
});
