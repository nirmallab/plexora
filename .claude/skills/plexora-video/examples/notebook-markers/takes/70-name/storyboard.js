// Name groups: 8 taken, 2 typed, 6 and 10 left alone, saved. Narration h01 h02. State M
TOOL = NAMES;
const page = scrollEl(UI.main, [[0, null], [3.4, scrollTo(step(NAMES), 110)]], 0.7);
const rows = (id, a, b) => () => { const p = UI.nameOf(a)().closest("tr, .sm-annot-row, [class*=row]"), q = UI.nameOf(b)().closest("tr, .sm-annot-row, [class*=row]"); return p; };
PV.story({
  duration: 26.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 26.2),
  screenPoses: { LIST: [487, 560, 1.97], FORM: [950, 420, 1.4], LOW: [950, 520, 1.5] },
  screenCam: [[0, "LIST"], [3.2, "LIST"], [4.2, "FORM"], [18.0, "FORM"], [19.0, "LOW"], [26.2, "LOW"]],
  voice: [[0.5, "h01"], [17.4, "h02"]],
  tracks(s) { page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...hit(2.8, UI.tool("name_groups"), { move: 0.9 }), [3.3, { do: "wait", until: () => !!UI.nameOf(10)(), label: "the clusters", max: 240 }], [3.6, { do: "move", to: [1540, 880], dur: 0.7 }],
    ...hit(8.6, UI.take(8), { move: 0.8 }), [9.8, { do: "ring", sel: rows("two", 2, 2), dur: 3.0, focus: false }],
    ...hit(14.6, UI.nameOf(2), { move: 0.7 }), [15.4, { do: "type", text: "Fibroblast", cps: 9 }], [16.9, { do: "key", key: "Enter" }],
    [17.8, { do: "ring", sel: rows("six", 6, 6), dur: 1.8, focus: false }], [18.2, { do: "ring", sel: rows("ten", 10, 10), dur: 1.4, focus: false }],
    ...hit(20.6, within(NAMES, "button", /^Save names$/), { move: 0.8 }), [21.2, { do: "wait", until: () => !!within(NAMES, "button", /^(Rerun|Edit names|Edit)$/)(), label: "saved", max: 400 }],
  ],
});
