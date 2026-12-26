// Which cells are there at each distance: fewer regulatory T cells beside the tumor. Narration e05. State G1
const band = (id, a, b) => () => { const g = UI.plot(GRAD)(), f = g._fullLayout, d = g._fullData.find((e) => e.name === "Treg"), X = (v) => f.xaxis._offset + f.xaxis.c2p(v), Y = (v) => f.yaxis._offset + f.yaxis.c2p(v); let lo = Infinity, hi = -Infinity; for (let i = a; i <= b; i++) { const c = g.calcdata[d.index][i]; lo = Math.min(lo, c.s1 - c.s, c.s1); hi = Math.max(hi, c.s1 - c.s, c.s1); } return UI.over(g, "pv-bd-" + id, X(a - 0.5), Y(hi) - 5, X(b + 0.5), Y(lo) + 5); };
const middle = (id, a, b) => () => { const r = band(id, a, b)().getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; };
PV.story({
  duration: 14.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 14.4, { from: -1 }),
  screenPoses: { SIDE: [1130, 420, 1.3], RES: [950, 380, 1.65], TOP: [835, 350, 2.35] },
  screenCam: [[0, "SIDE"], [2.0, "SIDE"], [3.1, "TOP"], [11.2, "TOP"], [12.4, "RES"], [14.4, "RES"]],
  voice: [[0.5, "e05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    sidebar_("Cells by\\s*distance"), [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    ...PV.tap(0.4, UI.view("Cells by\\s*distance"), { move: 0.7 }), [1.7, { do: "wait", until: drawn(/Which cells are there at each distance/), label: "Cells by distance", max: 90 }], [1.9, { do: "move", to: [1240, 940], dur: 0.8 }],
    // the bar's own card gives the share
    [3.0, { do: "move", to: middle("near", 0, 0), dur: 0.8 }], [3.8, { do: "ring", sel: band("near", 0, 0), dur: 3.2, focus: false }],
    [7.2, { do: "move", to: middle("far", 6, 6), dur: 1.0 }], [8.2, { do: "ring", sel: band("far", 6, 6), dur: 2.4, focus: false }],
    [11.0, { do: "move", to: [1240, 940], dur: 0.9 }],
  ],
});
