// Clustering on the corrected values: resolution, run, nineteen clusters with names. Narration c01-c03. State B1
const names = () => { const c = step(CLUSTER)(); return !!c?.querySelector(".sm-names-cols td") && !!c.querySelector(".js-plotly-plot .main-svg"); };
const plot = () => step(CLUSTER)().querySelector(".js-plotly-plot");
// a settings row: its label and what stands beside it
const row = (label) => () => {
  const l = [...step(CLUSTER)().querySelectorAll(".sm-form-label")].find((e) => e.offsetParent && e.textContent.trim().startsWith(label));
  if (!l) return null;
  let e = document.getElementById("pv-row-" + label);
  if (!e) { e = document.createElement("div"); e.id = "pv-row-" + label; l.offsetParent.appendChild(e); }
  Object.assign(e.style, { position: "absolute", left: l.offsetLeft - 6 + "px", top: l.offsetTop - 1 + "px", width: "600px", height: l.offsetHeight + 2 + "px" });
  return e;
};
PV.story({
  duration: 28.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 28.4),
  screenPoses: { SET: [950, 545, 1.75], MAP: [860, 650, 1.42], NAMES: [760, 640, 1.6] },
  screenCam: [[0, "SET"], [17.4, "SET"], [17.6, "MAP"], [23.6, "MAP"], [24.8, "NAMES"], [28.4, "NAMES"]],
  voice: [[0.5, "c01"], [12.2, "c02"], [17.9, "c03"]],
  tracks: scrollEl(UI.main, [[17.4, null], [17.45, 200]], 0.05),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 650], dur: 0.05 }],
    [2.4, { do: "ring", sel: row("Markers"), dur: 3.0, focus: false }],
    [5.8, { do: "ring", sel: row("Resolution"), dur: 5.6, focus: false }], [5.4, { do: "move", to: UI.slider(CLUSTER, 0.6), dur: 0.9 }],
    ...PV.tap(14.0, vis("button", /^Run clustering$/), { move: 0.9 }),
    [17.3, { do: "wait", until: names, label: "clustering", max: 300 }],
    [17.5, { do: "move", to: [1505, 700], dur: 0.9 }],
    [25.0, { do: "ring", sel: UI.part("pv-names", plot, 0.02, 0.0, 0.205, 0.875), dur: 3.0, focus: false }],
  ],
});
