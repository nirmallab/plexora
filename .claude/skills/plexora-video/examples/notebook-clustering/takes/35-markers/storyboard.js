// The markers: the heatmap, then one marker's spread from its own square. Narration m01-m03. State C13
const menu = vis("button, [role=menuitem]", /^FOXP3 as violins/);
const drawn = () => /^Spread of FOXP3/.test(vis(".sm-cell *", /^Spread of FOXP3 by group$/)()?.textContent.trim() || "");
const violin = () => { const g = [...document.querySelectorAll(".js-plotly-plot")].find((e) => e.offsetParent); return g; };
PV.story({
  duration: 27.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 27.4),
  screenPoses: { MAP: [950, 655, 1.27], ROW: [905, 740, 1.8], VIO: [950, 480, 1.4] },
  screenCam: [[0, "MAP"], [5.0, "MAP"], [6.2, "ROW"], [17.9, "ROW"], [19.1, "VIO"], [27.4, "VIO"]],
  voice: [[0.5, "m01"], [12.0, "m02"], [19.6, "m03"]],
  tracks: scrollEl(UI.main, [[0, 256]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 700], dur: 0.05 }],
    [6.0, { do: "ring", sel: UI.heatRow(33), dur: 6.0, focus: false }],
    [7.2, { do: "move", to: UI.square(33, "FOXP3"), dur: 1.2 }],
    [15.3, { do: "click" }],
    ...PV.tap(16.2, menu, { move: 0.7 }),
    [18.0, { do: "wait", until: drawn, label: "violins", max: 60 }],
    [18.1, { do: "move", to: [1505, 760], dur: 0.9 }],
    [21.4, { do: "ring", sel: UI.part("pv-vio", violin, 0.605, 0.02, 0.66, 0.9), dur: 3.2, focus: false }],
  ],
});
