// Adjusted for repair status, in More settings. Narration g04. State P3; the step is added off film
TOOL = SURV;
PV.story({
  duration: 11.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 11.8, { from: -1 }),
  screenPoses: { FORM: [950, 350, 1.6], PICK: [950, 500, 1.6] },
  screenCam: [[0, "FORM"], [3.0, "FORM"], [4.1, "PICK"], [7.6, "PICK"], [8.6, "FORM"], [11.8, "FORM"]],
  voice: [[0.6, "g04"]],
  tracks(s) { if (s > 0.1) scrollEl(UI.main, [[0, scrollTo(step(SURV), 140)]])(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1240, 620], dur: 0.05 }],
    [0.02, { do: "wait", until: drive(() => press(document.querySelector(UI.tool("survival"))), () => !!within(SURV, "button", /^Run survival analysis$/)(), () => press(UI.pick("Count each")()), () => press(UI.opt("patient")()),
      () => /patient/.test(UI.pick("Count each")()?.textContent || ""), () => { const m = document.querySelector(UI.main); m.scrollTop = scrollTo(step(SURV), 140)(); return true; }, () => true), label: "the step", max: 60 }],
    ...PV.tap(1.6, UI.more, { move: 0.9 }),
    ...PV.tap(3.4, within(SURV, "button", /^Choose$/), { move: 0.7 }), ...PV.tap(5.0, UI.choice("MMR"), { move: 0.7, ring: false }),
    ...PV.tap(6.8, vis(".sm-ui-picker .sm-ui-pop-x"), { move: 0.7, ring: false }),
    ...PV.tap(8.6, within(SURV, "button", /^Run survival analysis$/), { move: 1.0 }),
  ],
});
