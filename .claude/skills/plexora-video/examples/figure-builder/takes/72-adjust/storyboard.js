// Chapter 4: adjust. ⌘-click picks panel D (the stroma) out of the layout group; Quick
// Edit -> Add channel -> CD68 from the marker list (clicked, not typed: the kit's type
// cue does not reach a combobox), its contrast's high end pulled down; Done redraws the
// panel. Rendering -> Copy; ⌘A; Rendering -> Apply: every panel gets the same channels
// (matched by name). Narration j01-j04.
const hiThumb = (shift = 0) => () => {
  const e = document.querySelector(UI.qeHigh);
  if (!e) return null;
  const b = e.getBoundingClientRect();
  const f = (e.value - e.min) / (e.max - e.min || 1);
  return [b.left + 8 + Math.max(0.04, f + shift) * (b.width - 16), b.top + b.height / 2];
};
PV.story({
  duration: 23.0, hd: false,
  hud: hud(LABEL, N, [[0.4, 4, "Adjust"]], 23.0),
  screenPoses: { PD: [1000, 700, 1.5], TOPI: [1700, 300, 1.8], QE: [1560, 640, 1.45], REND: [1700, 560, 1.8] },
  screenCam: [[0, "F"], [0.5, "F"], [1.1, "PD"], [2.0, "PD"], [2.6, "TOPI"], [3.6, "TOPI"], [4.3, "QE"],
              [13.6, "QE"], [14.3, "REND"], [16.7, "REND"], [17.2, "F"], [17.6, "F"], [18.1, "REND"],
              [20.3, "REND"], [20.9, "F"], [23.0, "F"]],
  voice: [[0.5, "j01"], [6.9, "j02"], [12.4, "j03"], [14.6, "j04"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [0.2, { do: "move", to: [1400, 640], dur: 0.4 }],
    [0.6, { do: "click" }],
    ...PV.tap(0.8, UI.inPanel(3, 0.5, 0.5), { move: 0.8, ring: false, mod: "Meta" }),
    ...PV.tap(2.4, UI.quickEdit, { move: 0.7 }),
    ...PV.tap(5.2, UI.qeAdd, { move: 0.9 }),
    ...PV.tap(7.0, UI.qeLastName, { move: 0.5 }),
    [8.3, { do: "call", fn: () => { UI.qeOption("CD68")()?.scrollIntoView({ block: "nearest" }); } }],
    ...PV.tap(8.5, UI.qeOption("CD68"), { move: 0.6 }),
    ...drag(10.0, hiThumb(0), hiThumb(-0.3), { move: 0.7, carry: 0.9 }),
    ...PV.tap(12.3, UI.qeDone, { move: 0.8 }),
    ...PV.tap(14.4, UI.rendering, { move: 0.8 }),
    ...PV.tap(15.8, UI.copyRendering, { move: 0.5 }),
    [16.9, { do: "move", to: [1400, 700], dur: 0.5 }],
    key(17.5, "Meta+a", "⌘+A"),
    ...PV.tap(17.9, UI.rendering, { move: 0.8 }),
    ...PV.tap(19.3, UI.applyRendering, { move: 0.5 }),
    [20.6, { do: "move", to: [1400, 760], dur: 0.8 }],
  ],
});
