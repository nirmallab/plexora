// Name groups: the suggestions accepted, then cluster 26 named by hand. Narration f02-f04. State M2
const chip = (m) => () => { const row = document.querySelector(UI.eye(26)).closest("tr, .sm-annot-row, [role=row]"); return [...row.querySelectorAll("*")].filter((e) => e.textContent.trim() === m).pop(); };
const cog = () => step(NAME)().querySelector(".sm-cog");
PV.story({
  duration: 28.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 28.2, { from: -1 }),
  screenPoses: { NAMED: [950, 600, 1.35], LIST: [950, 742, 1.6], ROW: [950, 470, 1.8], IN: [860, 440, 2.5] },
  screenCam: [[0, "NAMED"], [2.0, "NAMED"], [2.1, "LIST"], [6.4, "LIST"], [7.6, "ROW"], [11.2, "ROW"], [12.6, "IN"], [23.8, "IN"], [24.8, "ROW"], [28.2, "ROW"]],
  voice: [[0.5, "f02"], [7.0, "f03"], [19.8, "f04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(() => step(NAME)(), 120)], [1.8, null], [1.9, () => document.querySelector(UI.main).scrollHeight], [6.0, null], [6.05, scrollTo(() => document.querySelector(UI.eye(26)), 420)]], 0.05),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 500], dur: 0.05 }],
    ...PV.tap(0.4, cog, { move: 0.7 }),
    [1.75, { do: "wait", until: () => !!document.querySelector(UI.eye(5)), label: "the names", max: 60 }],
    ...PV.tap(2.5, within(NAME, "button", /^Accept suggestions$/), { move: 0.8 }),
    ...PV.tap(4.7, within(NAME, "button", /^Show all/), { move: 0.7, ring: false }),
    [5.9, { do: "wait", until: () => !!document.querySelector(UI.eye(26)), label: "all of them", max: 60 }],
    [6.6, { do: "move", to: [1505, 500], dur: 0.7 }],
    [8.9, { do: "ring", sel: () => UI.nameBox(26)(), dur: 2.0, focus: false }],
    [12.2, { do: "ring", sel: chip("CD20L"), dur: 7.0, focus: false }],
    ...PV.tap(24.6, UI.nameBox(26), { move: 0.9, ring: false }),
    [25.9, { do: "key", key: "Meta+A" }], [26.1, { do: "type", text: "B cell", cps: 12 }],
    [27.0, { do: "key", key: "Enter" }],
  ],
});
