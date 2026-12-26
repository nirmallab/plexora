// One question, named first. Narration g03. State K3
TOOL = COMP;
const pickIn = (label) => () => { const l = [...step(COMP)().querySelectorAll(".sm-form-label")].find((e) => e.offsetParent && e.textContent.trim() === label), y = l.getBoundingClientRect(); return [...step(COMP)().querySelectorAll("button")].filter((e) => e.offsetParent && /^Choose$/.test(e.textContent.trim())).find((e) => Math.abs(e.getBoundingClientRect().top + e.getBoundingClientRect().height / 2 - y.top - y.height / 2) < 16); };
PV.story({
  duration: 8.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 8.8, { from: -1 }),
  screenPoses: { FORM: [950, 340, 1.55], PICK: [950, 440, 1.55] },
  screenCam: [[0, "FORM"], [2.2, "FORM"], [3.2, "PICK"], [8.8, "PICK"]],
  voice: [[0.4, "g03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 140)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => { const b = UI.gear(); return !!b && press(b); }, () => !!UI.row(COMP, "Values")(), () => { document.querySelector(UI.main).scrollTop = scrollTo(step(COMP), 140)(); return true; }, () => true), label: "the settings", max: 60 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1340, 620], dur: 0.05 }],
    ...PV.tap(2.9, pickIn("Values"), { move: 0.7 }), [4.1, { do: "type", text: "CD8", cps: 10 }], ...PV.tap(4.7, UI.choice("CD8 T cell, outer edge"), { move: 0.5, ring: false }), ...PV.tap(6.0, vis(".sm-ui-picker .sm-ui-pop-x"), { move: 0.3, ring: false }),
    ...PV.tap(6.8, within(COMP, "button", /^Run as v2$/), { move: 0.8 }),
  ],
});
