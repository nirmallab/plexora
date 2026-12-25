// How soon: Survival is added, its time and its event, each patient once. Narration f01. State P2
TOOL = SURV;
const list = scrollEl(".sm-tools", [[0, 0], [0.05, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.7);
const page = scrollEl(UI.main, [[0, null], [2.6, scrollTo(step(SURV), 140)]], 0.8);
PV.story({
  duration: 10.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 10.8),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 390, 1.48] },
  screenCam: [[0, "LIST"], [2.3, "LIST"], [3.2, "FORM"], [10.8, "FORM"]],
  voice: [[0.5, "f01"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 760], dur: 0.05 }],
    ...PV.tap(0.9, UI.tool("survival"), { move: 0.8 }),
    [2.4, { do: "wait", until: () => !!within(SURV, "button", /^Run survival analysis$/)(), label: "step added", max: 30 }],
    [3.2, { do: "ring", sel: UI.row(SURV, "Follow-up time"), dur: 1.3, focus: false }],
    [4.5, { do: "ring", sel: UI.row(SURV, "Event"), dur: 1.0, focus: false }],
    ...PV.tap(5.1, UI.pick("Count each"), { move: 0.7 }), ...PV.tap(6.4, UI.opt("patient"), { move: 0.5, ring: false }),
    ...PV.tap(7.7, within(SURV, "button", /^Run survival analysis$/), { move: 0.9 }),
  ],
});
