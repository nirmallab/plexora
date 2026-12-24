// The same gates on the data: Done fits the other four samples (the wait cue cuts it), then sample one alone, CD45
// against E-cadherin, and its gate dragged down. Narration d01-d04. State C, the Gate step open

const fitted = () => { const c = step(GATE)(); return !!c && /Applied/.test(c.querySelector(".sm-cell-head, header, .sm-cell-title").parentElement.textContent) && !!UI.mark("CD45")()?.offsetParent && c.getBoundingClientRect().height > 600; };
PV.story({
  duration: 36.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 36.0, { from: 0.4 }),
  screenPoses: { STEP: [950, 695, 1.55], PAIR: [1150, 690, 1.9] },
  screenCam: [[0, "F"], [0.9, "F"], [2.0, "STEP"], [18.6, "STEP"], [19.8, "PAIR"], [36.0, "PAIR"]],
  voice: [[0.4, "d01"], [7.2, "d02"], [14.0, "d03"], [25.1, "d04"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [1.8, { do: "move", to: [830, 800], dur: 1.2 }],
    [3.8, { do: "ring", sel: UI.images, dur: 2.6, focus: false }],
    ...PV.tap(9.2, UI.gateDone, { move: 1.0 }),
    [10.9, { do: "wait", until: fitted, label: "gates fitted", max: 90 }],
    [11.2, { do: "move", to: [830, 800], dur: 1.0 }],
    ...PV.tap(14.5, UI.images, { move: 0.9, ring: false }),
    ...PV.tap(15.9, UI.only("Sample_1"), { move: 0.7, ring: false }),
    ...PV.tap(17.2, UI.images, { move: 0.6, ring: false }),
    [18.6, { do: "move", to: [1240, 820], dur: 1.2 }],
    [20.0, { do: "ring", sel: within(GATE, "button", /^Ecad$/), dur: 3.4, focus: false }],
    [26.4, { do: "move", to: UI.grip(1), dur: 1.1 }],
    [30.4, { do: "down" }],
    [30.6, { do: "move", to: () => { const r = UI.grip(1)().getBoundingClientRect(); return [r.left + r.width / 2 - 42, r.top + r.height / 2]; }, dur: 2.2 }],
    [33.0, { do: "up" }],
    [33.6, { do: "move", to: [1300, 860], dur: 0.9 }],
  ],
});
