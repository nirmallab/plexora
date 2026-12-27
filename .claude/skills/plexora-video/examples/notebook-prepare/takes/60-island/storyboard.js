// A loop round the far island: what is in it, and where it is in the tissue. Narration g01 g02 g03. State U
TOOL = MAP;
const LOOP = [[0.898, 0.846], [0.97, 0.846], [0.976, 0.958], [0.898, 0.958], [0.893, 0.856]];
const popLine = (re) => [...document.querySelectorAll("body *")].filter((e) => e.offsetParent && !e.closest(".sm-emb-legend-row") && re.test(e.textContent.trim()) && /%/.test(e.textContent) && e.textContent.length < 60).pop();
const imageLine = (name) => [...step(MAP)().querySelectorAll("button, [role=option], .sm-emb-legend-row, li")].filter((e) => e.offsetParent && e.textContent.trim().startsWith(name)).pop();
const imagesHead = () => [...step(MAP)().querySelectorAll("*")].filter((e) => e.offsetParent && !e.children.length && e.textContent.trim() === "Images").pop();
const picked = (name) => !!canvasOf() && !!imageLine(name) && getComputedStyle(imageLine(name).querySelector("span, b, strong") || imageLine(name)).fontWeight >= 600;
const at = (x, y) => () => { const r = canvasOf().getBoundingClientRect(); return [r.left + r.width * x, r.top + r.height * y]; };
const page = scrollEl(UI.main, [[0, scrollTo(step(MAP), 110)], [20.2, scrollTo(step(MAP), 110)]], 0.03);
const over = () => !!UI.seg(/^Tissue map$/)() && imageUp(MAP)();
PV.story({
  duration: 42.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 42.8),
  screenPoses: { ALL: [1130, 432, 1.25], MAP: [860, 500, 1.6], POP: [1240, 560, 1.5], TIS: [835, 560, 1.75], FIELD: [880, 580, 2.6] },
  screenCam: [[0, "MAP"], [6.0, "MAP"], [7.0, "ALL"], [9.6, "ALL"], [10.6, "POP"], [17.6, "POP"], [18.6, "ALL"], [24.4, "ALL"], [25.4, "TIS"], [31.0, "TIS"], [33.0, "FIELD"], [42.8, "FIELD"]],
  voice: [[0.5, "g01"], [17.7, "g02"], [30.5, "g03"]],
  tracks(s) { page(s); },
  cues: [
    [0.02, { do: "wait", until: colored(/cell_type/), label: "the map", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 900], dur: 0.05 }],
    ...hit(2.2, within(MAP, "button", /^Select cells$/), { move: 0.8 }),
    [2.5, { do: "move", to: at(...LOOP[0]), dur: 0.7 }], [3.3, { do: "down" }], ...LOOP.slice(1).map((q, i) => [3.35 + i * 0.3, { do: "move", to: at(...q), dur: 0.28 }]), [3.4 + (LOOP.length - 1) * 0.3, { do: "up" }],
    ...hit(7.6, UI.acc("Annotate"), { move: 0.9 }), ...hit(9.0, UI.menu(/^What.s in the selection/), { move: 0.7 }), [9.5, { do: "move", to: [1540, 900], dur: 0.6 }],
    [11.4, { do: "ring", sel: () => popLine(/^Plasma cell/), dur: 0.9, focus: false }], [12.2, { do: "ring", sel: () => popLine(/^B cell/), dur: 0.9, focus: false }], [13.0, { do: "ring", sel: () => popLine(/^Fibroblast/), dur: 1.0, focus: false }], [14.8, { do: "ring", sel: () => popLine(/^Colitis_B/), dur: 2.4, focus: false }],
    [17.8, { do: "key", key: "Escape" }],
    ...hit(19.7, UI.view("Image ?overlay"), { move: 0.9 }), [20.1, { do: "wait", until: over, label: "the images", max: 240 }],
    ...hit(21.6, UI.seg(/^Tissue map$/), { move: 0.6 }), [21.9, { do: "wait", until: () => !!imagesHead(), label: "the list of images", max: 60 }], ...hit(22.7, imagesHead, { move: 0.4, ring: false }), ...hit(23.7, () => imageLine("Colitis_B"), { move: 0.5 }), [23.9, { do: "wait", until: () => picked("Colitis_B"), label: "Colitis_B", max: 240 }], [24.2, { do: "move", to: [1240, 940], dur: 0.7 }],
    [25.6, { do: "ring", sel: UI.part("field", 0.522, 0.61, 0.642, 0.727), dur: 4.6, focus: false }],
  ],
});
