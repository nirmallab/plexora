// How to read the curves: steps, ticks, the two halves, and how many are left. Narration f02-f04. State P3
TOOL = SURV;
const legend = () => { const g = UI.plot(SURV)(), r = g.getBoundingClientRect(), q = g.querySelector(".legend").getBoundingClientRect(); return UI.over(g, "pv-lg", q.left - r.left - 4, q.top - r.top - 2, q.right - r.left + 4, q.bottom - r.top + 2); };
const numbers = () => { const g = UI.plot(SURV)(), s = g._fullLayout._size; return UI.over(g, "pv-nm", s.l - 60, s.t + s.h + 50, s.l + s.w, s.t + s.h + 106); };
const thousand = () => { const g = UI.plot(SURV)(), f = g._fullLayout, s = f._size, x = f.xaxis._offset + f.xaxis.c2p(1000); return UI.over(g, "pv-th", x - 22, s.t + s.h + 68, x + 22, s.t + s.h + 88); };
PV.story({
  duration: 35.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 35.6, { from: -1 }),
  screenPoses: { RES: [950, 360, 1.5], TOP: [850, 300, 1.75], LINES: [930, 340, 1.65], LOW: [900, 470, 1.8] },
  screenCam: [[0, "RES"], [1.0, "RES"], [2.2, "TOP"], [10.0, "TOP"], [11.0, "LINES"], [23.4, "LINES"], [24.6, "LOW"], [35.6, "LOW"]],
  voice: [[0.5, "f02"], [10.7, "f03"], [24.0, "f04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(SURV), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [0.8, { do: "ring", sel: UI.data("start", -30, 70, 0.93, 1.03), dur: 1.6, focus: false }],
    [6.3, { do: "ring", sel: UI.data("ticks", 1500, 2010, 0.42, 0.52), dur: 3.2, focus: false }],
    [11.0, { do: "ring", sel: legend, dur: 4.8, focus: false }],
    [17.2, { do: "ring", sel: UI.data("lowhalf", 255, 370, 0.44, 0.56), dur: 2.8, focus: false }],
    [20.4, { do: "ring", sel: UI.data("highhalf", 1420, 1545, 0.44, 0.56), dur: 2.8, focus: false }],
    [24.6, { do: "ring", sel: numbers, dur: 3.6, focus: false }],
    [28.6, { do: "ring", sel: thousand, dur: 5.6, focus: false }],
  ],
});
