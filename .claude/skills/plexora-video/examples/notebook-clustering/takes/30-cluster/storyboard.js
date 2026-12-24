// Clustering on the corrected values: a high resolution, run, fifty clusters. Narration c01-c03. State B1
const names = () => { const c = step(CLUSTER)(); return !!c?.querySelector(".sm-names-cols td") && !!c.querySelector(".js-plotly-plot .main-svg"); };
const plot = () => step(CLUSTER)().querySelector(".js-plotly-plot");
// a settings row: its label and what stands beside it
const row = (label) => () => {
  const l = [...step(CLUSTER)().querySelectorAll(".sm-form-label")].find((e) => e.offsetParent && e.textContent.trim().startsWith(label));
  if (!l) return null;
  let e = document.getElementById("pv-row-" + label);
  if (!e) { e = document.createElement("div"); e.id = "pv-row-" + label; l.offsetParent.appendChild(e); }
  Object.assign(e.style, { position: "absolute", pointerEvents: "none", left: l.offsetLeft - 6 + "px", top: l.offsetTop - 1 + "px", width: "600px", height: l.offsetHeight + 2 + "px" });
  return e;
};
PV.story({
  duration: 27.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 27.6),
  screenPoses: { SET: [950, 545, 1.75], MAP: [950, 655, 1.27] },
  screenCam: [[0, "SET"], [18.5, "SET"], [18.6, "MAP"], [27.6, "MAP"]],
  voice: [[0.5, "c01"], [12.2, "c02"], [18.9, "c03"]],
  tracks: scrollEl(UI.main, [[18.4, null], [18.45, 256]], 0.05),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 650], dur: 0.05 }],
    [2.4, { do: "ring", sel: row("Markers"), dur: 2.6, focus: false }],
    [5.4, { do: "ring", sel: row("Resolution"), dur: 6.2, focus: false }], [5.4, { do: "move", to: UI.slider(CLUSTER, 0.9), dur: 0.9 }],
    ...PV.tap(13.2, UI.slider(CLUSTER, 1.3), { move: 0.8, ring: false }),
    ...PV.tap(15.4, vis("button", /^Run clustering$/), { move: 0.9 }),
    [18.3, { do: "wait", until: names, label: "clustering", max: 300 }],
    [18.5, { do: "move", to: [1505, 700], dur: 0.9 }],
    [19.0, { do: "ring", sel: UI.part("pv-names", plot, 0.02, 0.0, 0.205, 0.9), dur: 2.6, focus: false }],
  ],
});
