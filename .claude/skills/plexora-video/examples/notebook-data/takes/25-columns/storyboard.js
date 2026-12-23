// Step 2, the Columns page (scimapColumns.js): the one that matters for a CSV. The two bins
// (Markers, Metadata) and why the user sorts them; Area moved to Markers with the arrow and
// brought back with Undo (real); Reset ringed; the column mapping, Detected, Image ID's menu
// opened and closed; the pixel size typed (0.325 µm/px, the Orion scanner's); Next (real).
// Narration d01-d10.
const S = "main.sm-setup";
const SC = scrollEl(S, [[0, 0], [70.6, 0], [70.8, 2000]], 1.0);
const MARK = () => document.querySelector(UI.pane("markers"));
const META = () => document.querySelector(UI.pane("metadata"));
PV.story({
  duration: 84.5, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 84.5, 0.2),
  tracks(s) { SC(s); },
  async setup() { await openStep("columns"); },
  screenPoses: { LISTS: [830, 720, 1.4], LEFT: [800, 760, 1.45], RIGHT: [1120, 760, 1.45], MAP: [830, 470, 1.4],
                 PIX: [830, 820, 1.4] },
  screenCam: [[0, "F"], [5.2, "F"], [6.0, "LISTS"], [15.2, "LISTS"], [15.8, "LEFT"], [19.8, "LEFT"], [20.4, "RIGHT"], [25.4, "RIGHT"],
              [26.0, "LISTS"], [46.8, "LISTS"], [47.6, "MAP"], [70.2, "MAP"], [71.0, "F"], [72.4, "F"], [73.2, "PIX"],
              [80.8, "PIX"], [81.6, "F"], [84.5, "F"]],
  voice: [[0.3, "d01"], [5.6, "d02"], [15.2, "d03"], [26.0, "d04"], [30.4, "d05"], [39.0, "d06"], [47.4, "d07"], [55.9, "d08"],
          [62.8, "d09"], [70.6, "d10"]],
  captions: [[0.5, 5.0, "A CSV table  ·  Columns"], [6.4, 14.8, "Markers: read as expression   ·   Metadata: kept with each cell"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [1.6, { do: "ring", sel: () => document.querySelector(".sm-cb-panes"), dur: 3.0, focus: false }],
    [7.6, { do: "ring", sel: MARK, dur: 2.6, focus: false }],
    [10.8, { do: "ring", sel: META, dur: 2.6, focus: false }],
    [15.8, { do: "ring", sel: MARK, dur: 3.6, focus: false }],
    [20.6, { do: "ring", sel: META, dur: 4.2, focus: false }],
    [26.4, { do: "ring", sel: () => document.querySelector(".sm-cb .sm-kit-pill") || near("Detected from the table")(), dur: 2.6 }],
    [30.6, { do: "move", to: off(UI.item("Area"), 46, 4), dur: 1.0 }],
    [31.4, { do: "ring", sel: UI.item("Area"), dur: 2.8 }],
    ...PV.tap(39.8, UI.item("Area"), { move: 0.5 }),
    ...PV.tap(41.0, UI.arrowToMarkers, { move: 0.6 }),
    [42.6, { do: "ring", sel: UI.item("Area"), dur: 1.0 }],
    ...PV.tap(43.2, UI.undo, { move: 0.8 }),
    [45.0, { do: "move", to: off(UI.reset, 0, 30), dur: 0.5 }],
    [45.2, { do: "ring", sel: UI.reset, dur: 1.6 }],
    [47.8, { do: "ring", sel: UI.map, dur: 2.6, focus: false }],
    [48.0, { do: "move", to: off(UI.map, 0, 90), dur: 0.9 }],
    [52.4, { do: "ring", sel: () => document.querySelector(".sm-cb-field[data-role=x] .sm-cb-detected, .sm-cb-detected"), dur: 2.0 }],
    [56.4, { do: "ring", sel: UI.role("x"), dur: 1.4 }],
    [57.8, { do: "ring", sel: UI.role("y"), dur: 1.4 }],
    [59.6, { do: "ring", sel: UI.role("cell_id"), dur: 2.0 }],
    [63.2, { do: "ring", sel: UI.role("image_id"), dur: 2.4 }],
    ...PV.tap(65.6, UI.roleSel("image_id"), { move: 0.8 }),
    keycap(68.4, "Escape", "Esc"),
    ...PV.tap(73.8, UI.pixel, { move: 0.9 }),
    [75.2, { do: "type", text: "0.325", cps: 7 }],
    [76.8, { do: "ring", sel: UI.pixelCard, dur: 2.4, focus: false }],
    keycap(79.6, "Tab", "Tab"),
    ...PV.tap(81.4, UI.next, { move: 0.9 }),
  ],
});
