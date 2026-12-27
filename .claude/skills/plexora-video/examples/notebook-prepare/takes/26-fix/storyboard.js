// Normalize to 200, then Run all: PCA is out of date. Narration c06. State D
const done = (title) => () => { const c = step(title)(); return !!c && /\bv2\b/.test(c.innerText) && /\bDone\b/.test(c.innerText) && !/Running|Queued|Out of date|Stale/i.test(c.innerText); };
const page = scrollEl(UI.main, [[0, null]]);
PV.story({
  duration: 12.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 12.4),
  screenPoses: { TOP: [950, 330, 1.6] },
  screenCam: [[0, "TOP"], [12.4, "TOP"]],
  voice: [[0.5, "c06"]],
  tracks(s) { page(s); },
  cues: [
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 640], dur: 0.05 }],
    ...hit(1.5, within(NORM, 'button[aria-label="Settings"]'), { move: 0.9 }), [1.9, { do: "wait", until: () => !!UI.number(NORM, "Counts per cell")(), label: "the settings", max: 60 }],
    ...hit(4.6, UI.number(NORM, "Counts per cell"), { move: 0.8 }), [4.8, { do: "call", fn: setField(UI.number(NORM, "Counts per cell")) }], [5.4, { do: "type", text: "200", cps: 6 }],
    ...hit(7.6, within(NORM, "button", /^Run as v2$/), { move: 0.9 }), [8.0, { do: "wait", until: () => done(NORM)() && !!UI.plot(NORM)()?.querySelector(".bars path, .barlayer path"), label: "Normalize again", max: 400 }],
    [8.3, { do: "move", to: [1190, 760], dur: 0.6 }],
    ...hit(10.7, vis("button", /^Run all$/), { move: 0.9 }), [11.2, { do: "wait", until: done(PCAN), label: "PCA again", max: 900 }],
  ],
});
