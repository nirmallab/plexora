// Every cluster named, saved: eleven groups, then View in tissue. Narration f05 f06 and the start of g01. State D
const saved = () => { const c = step(NAME)(); return !!c?.querySelector(".js-plotly-plot .main-svg") && !!c.querySelector(".sm-view-tissue") && /^11 groups across/m.test(c.innerText); };
PV.story({
  duration: 15.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 15.6, { from: -1 }),
  screenPoses: { LIST: [950, 700, 1.6], RES: [950, 640, 1.4], SUM: [800, 830, 2.0] },
  screenCam: [[0, "LIST"], [9.6, "LIST"], [9.7, "SUM"], [12.6, "SUM"], [13.4, "RES"], [15.6, "RES"]],
  voice: [[0.6, "f05"], [10.0, "f06"], [13.2, "g01"]],
  async setup() { step(NAME)().querySelector(".sm-cog").click(); },
  tracks: scrollEl(UI.main, [[0, null], [0.12, () => document.querySelector(UI.main).scrollHeight], [9.4, null], [9.45, () => document.querySelector(UI.main).scrollHeight]], 0.03),
  cues: [
    [0.05, { do: "wait", until: () => !!document.querySelector(UI.eye(5)), label: "the names", max: 60 }],
    [0.3, { do: "cursor", show: true }], [0.3, { do: "move", to: [1505, 600], dur: 0.05 }],
    [2.2, { do: "ring", sel: UI.part("pv-same", () => UI.nameBox(1)()?.closest("tr, .sm-annot-row, [role=row]"), 0.0, 0.0, 1.0, 6.0), dur: 2.8, focus: false }],
    ...PV.tap(7.0, vis("button", /^Save names$/), { move: 0.9 }),
    [9.3, { do: "wait", until: saved, label: "saving names", max: 120 }],
    [10.0, { do: "ring", sel: () => [...step(NAME)().querySelectorAll("*")].filter((e) => e.offsetParent && /^11 groups across/.test(e.textContent.trim())).pop(), dur: 2.6, focus: false }],
    ...PV.tap(13.4, () => [...step(NAME)().querySelectorAll(".sm-view-tissue")].filter((e) => e.offsetParent).pop(), { move: 0.9, press: true }),
  ],
});
