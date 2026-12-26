// Cell aggregates: the patches of tumor, 60 px, run. Narration b01. State A
TOOL = AREAS;
const list = scrollEl(".sm-tools", [[0, 0], [0.6, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.9);
const page = scrollEl(UI.main, [[0, null], [6.4, scrollTo(step(AREAS), 140)]], [1.0]);
PV.story({
  duration: 18.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 18.4),
  screenPoses: { LIST: [487, 760, 1.97], LIB: [960, 540, 1.12], FORM: [950, 340, 1.6] },
  screenCam: [[0, "LIST"], [3.9, "LIST"], [4.8, "LIB"], [6.4, "LIB"], [7.4, "FORM"], [18.4, "FORM"]],
  voice: [[0.5, "b01"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(2.4, vis(".sm-tools button, .sm-tools a, .sm-tools [role=button]", /^Advanced analysis/), { move: 1.0 }),
    ...PV.tap(4.9, vis('button[aria-label="Add Cell aggregates"]'), { move: 0.9 }),
    [6.2, { do: "wait", until: () => !!UI.row(AREAS, "Purity")(), label: "step added", max: 30 }], [6.5, { do: "move", to: [1190, 640], dur: 0.8 }],
    [7.6, { do: "ring", sel: UI.row(AREAS, "Purity"), dur: 2.0, focus: false }], [9.9, { do: "ring", sel: UI.row(AREAS, "Cell labels"), dur: 1.4, focus: false }],
    ...PV.tap(11.0, UI.number(AREAS, "Radius"), { move: 0.6 }), [12.0, { do: "call", fn: setField(UI.number(AREAS, "Radius")) }], [12.2, { do: "type", text: "60", cps: 5 }],
    [13.2, { do: "ring", sel: UI.row(AREAS, "Radius"), dur: 2.2, focus: false }],
    ...PV.tap(15.6, within(AREAS, "button", /^Find aggregates$/), { move: 0.9 }),
  ],
});
