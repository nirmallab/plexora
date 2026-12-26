// What sits on each edge: everyone counted, 6.7% CD8 outside, 1.4% inside. Narration d05. State K1
const ready = drive(() => !!UI.view("By distance")(), pressed(UI.view("By distance")), drawn(/by distance from the edge/), () => true);
// the CD8 T cells' piece of one place's bar
const seg = (place) => () => { const g = UI.plot(EDGE)(), f = g._fullLayout, t = g.calcdata.find((d) => d[0].trace.name === "CD8 T cell"), names = (f.yaxis._categories || []).length ? f.yaxis._categories : f.yaxis.ticktext, i = names.findIndex((n) => String(n).toLowerCase().startsWith(place)), at = (f.yaxis._categories || []).length ? i : f.yaxis.tickvals[i], b = t.find((d) => Math.abs(d.p - at) < 0.1);
  const h = Math.abs(f.yaxis.c2p(1) - f.yaxis.c2p(0)) * 0.4, y = f.yaxis._offset + f.yaxis.c2p(b.p), x0 = f.xaxis._offset + f.xaxis.c2p(b.b), x1 = f.xaxis._offset + f.xaxis.c2p(b.b + b.s); return UI.over(g, "pv-cd8-" + place, x0 - 3, y - h - 3, x1 + 3, y + h + 3); };
PV.story({
  duration: 18.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 18.6, { from: -1 }),
  screenPoses: { CURVE: [900, 420, 1.6], ALL: [1130, 420, 1.3], BARS: [860, 350, 1.7] },
  screenCam: [[0, "CURVE"], [4.2, "CURVE"], [5.2, "ALL"], [6.6, "ALL"], [7.8, "BARS"], [18.6, "BARS"]],
  voice: [[0.5, "d05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(EDGE), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "By distance", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 800], dur: 0.05 }],
    [0.5, { do: "ring", sel: UI.data("high", -52, -44, 0.225, 0.275), dur: 3.4, focus: false }],
    ...PV.tap(5.2, UI.view("What sits on each edge"), { move: 0.8 }), [6.6, { do: "wait", until: drawn(/around the edge of/), label: "the bars", max: 240 }], [6.8, { do: "move", to: [1500, 800], dur: 0.6 }],
    [9.0, { do: "ring", sel: seg("outside"), dur: 3.2, focus: false }], [12.4, { do: "ring", sel: seg("inside"), dur: 5.4, focus: false }],
  ],
});
