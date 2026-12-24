// Every cluster named, saved: ten groups, then View in tissue. Narration f04 f05 and the start of g01. State D
const saved = () => { const c = step(NAME)(); return !!c?.querySelector(".js-plotly-plot .main-svg") && !!c.querySelector(".sm-view-tissue"); };
PV.story({
  duration: 15.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 15.2, { from: -1 }),
  screenPoses: { LIST: [950, 742, 1.6], RES: [950, 720, 1.5] },
  screenCam: [[0, "LIST"], [9.4, "LIST"], [9.5, "RES"], [15.2, "RES"]],
  voice: [[0.5, "f04"], [9.8, "f05"], [12.9, "g01"]],
  tracks: scrollEl(UI.main, [[0, 253], [9.3, null], [9.35, 458]], 0.05),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 600], dur: 0.05 }],
    [1.8, { do: "ring", sel: UI.part("pv-same", () => UI.nameBox(7)()?.closest("tr, .sm-annot-row, [role=row]"), 0.0, 0.0, 1.0, 5.0), dur: 3.0, focus: false }],
    ...PV.tap(7.2, vis("button", /^Save names$/), { move: 0.9 }),
    [9.2, { do: "wait", until: saved, label: "saving names", max: 120 }],
    [10.0, { do: "ring", sel: () => [...step(NAME)().querySelectorAll("*")].filter((e) => e.offsetParent && /^10 groups across/.test(e.textContent.trim())).pop(), dur: 2.4, focus: false }],
    ...PV.tap(13.0, () => [...step(NAME)().querySelectorAll(".sm-view-tissue")].filter((e) => e.offsetParent).pop(), { move: 0.9, press: true }),
  ],
});
