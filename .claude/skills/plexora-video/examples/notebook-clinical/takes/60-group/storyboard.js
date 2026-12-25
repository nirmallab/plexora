// A curve for each repair status: Sample groups, MMR. Narration g01. State P3
TOOL = SURV;
const list = scrollEl(".sm-tools", [[0, 0], [0.05, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.7);
const page = scrollEl(UI.main, [[0, null], [3.6, scrollTo(step(SURV), 140)]], 1.0);
PV.story({
  duration: 13.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 13.6),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 360, 1.55] },
  screenCam: [[0, "LIST"], [3.4, "LIST"], [4.4, "FORM"], [13.6, "FORM"]],
  voice: [[0.5, "g01"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(1.6, UI.tool("survival"), { move: 1.2 }),
    [3.4, { do: "wait", until: () => !!within(SURV, "button", /^Run survival analysis$/)(), label: "step added", max: 30 }],
    ...PV.tap(6.0, within(SURV, "button", /^Sample groups$/), { move: 1.0 }),
    ...PV.tap(7.9, UI.pick("Groups"), { move: 0.8 }), ...PV.tap(9.3, UI.opt("MMR"), { move: 0.6, ring: false }),
    ...PV.tap(11.0, within(SURV, "button", /^Run survival analysis$/), { move: 1.0 }),
  ],
});
