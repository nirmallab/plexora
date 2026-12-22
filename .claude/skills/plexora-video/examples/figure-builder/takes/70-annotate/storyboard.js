// Chapter 3, on: a click on the empty canvas clears the selection (a drag on a selected
// panel would move it); Annotate -> Arrow, drawn on panel A onto the CD8 T cells at the edge;
// Annotate -> Add a heading, a box drawn under the panels, the heading typed.
// Narration g01-g02.
PV.story({
  duration: 13.5, hd: false,
  hud: hud(LABEL, N, [[0.4, 3, "Label"]], 13.5),
  screenPoses: { MENU: [1080, 300, 1.6], PAGE: [950, 600, 1.5] },
  screenCam: [[0, "F"], [0.3, "F"], [0.9, "MENU"], [2.5, "MENU"], [3.1, "PAGE"], [4.9, "PAGE"], [5.4, "MENU"],
              [7.1, "MENU"], [7.7, "PAGE"], [12.6, "PAGE"], [13.5, "PAGE"]],
  voice: [[0.5, "g01"], [4.4, "g02"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [0.2, { do: "move", to: [1400, 640], dur: 0.4 }],
    [0.6, { do: "click" }],
    ...PV.tap(0.7, UI.annotate, { move: 0.7 }),
    ...PV.tap(1.8, UI.menuItem("line:arrow"), { move: 0.5 }),
    ...drag(2.9, UI.inPanel(0, 0.2, 0.14), UI.inPanel(0, 0.42, 0.34), { move: 0.6, carry: 0.8 }),
    ...PV.tap(5.0, UI.annotate, { move: 0.7 }),
    ...PV.tap(6.1, UI.menuItem("text:heading"), { move: 0.5 }),
    ...drag(7.2, UI.inPanel(1, 0.02, 1.18), UI.inPanel(3, 0.98, 1.3), { move: 0.6, carry: 0.7 }),
    [9.0, { do: "type", text: "CD8 T cells at the tumour edge", cps: 17 }],
    [11.2, { do: "key", key: "Escape" }],
    [11.4, { do: "move", to: [1400, 900], dur: 0.9 }],
  ],
});
