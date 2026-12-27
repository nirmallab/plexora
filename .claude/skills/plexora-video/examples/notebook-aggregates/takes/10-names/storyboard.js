// Name groups: five lymphocyte types under one name. Narration b01. State A
const page = scrollEl(UI.main, [[0, null], [5.3, scrollTo(step(NAME), 120)], [15.2, scrollTo(step(NAME), -40)], [17.8, scrollTo(step(NAME), 120)]], 0.8);
const FIVE = ["B cell", "T cell", "CD4 T cell", "Treg", "CD8 T cell"];
const named = (t, g, quick) => [...PV.tap(t, UI.nameBox(g), { move: quick ? 0.35 : 0.6, ring: false }), [t + (quick ? 0.7 : 1.0), { do: "call", fn: setField(UI.nameBox(g)) }], [t + (quick ? 0.75 : 1.1), { do: "type", text: "Lymphocyte", cps: quick ? 40 : 16 }]];
PV.story({
  duration: 21.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 21.6),
  screenPoses: { LIST: [487, 700, 1.97], ALL: [950, 420, 1.45] },
  screenCam: [[0, "LIST"], [4.6, "LIST"], [5.8, "ALL"], [21.6, "ALL"]],
  voice: [[0.5, "b01"]],
  tracks(s) { page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(3.4, UI.tool("name_groups"), { move: 0.9 }),
    [5.2, { do: "wait", until: () => !!UI.nameBox("Treg")(), label: "the names", max: 60 }],
    ...named(7.6, FIVE[0]), ...named(9.6, FIVE[1], 1), ...named(10.9, FIVE[2], 1), ...named(12.2, FIVE[3], 1), ...named(13.5, FIVE[4], 1),
    [14.9, { do: "call", fn: () => document.activeElement?.blur() }],
    ...PV.tap(16.4, within(NAME, "button", /^Save names$/), { move: 0.9 }), [18.2, { do: "move", to: [1340, 900], dur: 0.8 }],
  ],
});
