// Shared by every app take of "ROIs" (stage_take.sh puts it in front of each take's storyboard): the targets in the sheet, the
// HUD, the outlines drawn, and small helpers. A target is a selector, or a function returning an element or a page point.

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));
const last = (sel, text) => () => [...document.querySelectorAll(sel)].filter((e) => e.offsetParent && (!text || text.test(e.textContent.trim()))).pop();
// boxes over the page (elements a ring can go round), beside an element and scrolled with it
const over = (host, id, l, t, w, h) => {
  let e = document.getElementById(id); if (!e) { e = document.createElement("div"); e.id = id; e.style.position = "absolute"; e.style.pointerEvents = "none"; host.appendChild(e); if (getComputedStyle(host).position === "static") host.style.position = "relative"; }
  Object.assign(e.style, { left: l + "px", top: t + "px", width: w + "px", height: h + "px" }); return e;
};
const shown = (e) => !!e && e.offsetParent !== null && e.getBoundingClientRect().width > 0;
const RG = ".sm-rg ";
const busy = () => [...document.querySelectorAll(".sm-rg .sm-spin")].some(shown);
const UI = {
  open: vis('.sm-tbtn[data-guide="tool:regions"]'), close: vis('button[aria-label="Close ROIs"]'),
  tool: (name) => vis(RG + `.plx-draw-bar-button[aria-label^="${name}"]:not(.plx-draw-bar-mode)`),       // Select, Polygon, Freehand, Rectangle, Magic select
  how: (name) => vis(RG + `.plx-draw-bar-mode[aria-label^="${name}"]`), magic: (name) => vis(".plx-magic-mode, .plx-magic-head button", new RegExp("^" + name)),
  done: vis(RG + ".plx-draw-bar-done"), undo: vis(RG + "button[aria-label=Undo]"),
  color: vis('button[aria-label="Color cells by"]'), image: vis('button[aria-label*="Choose another image"]'),
  mode: (name) => vis(RG + ".sm-ui-seg-opt", new RegExp("^" + name + "$")),                                    // Tissue map, Image overlay
  import: vis(RG + ".sm-rg-importbtn"), drop: vis(RG + "*", /^Drop ROI files here\s*or click to choose$/),
  search: vis(RG + 'input[placeholder="Search ROIs"], .sm-rg input[aria-label="Search ROIs"]'), source: vis(RG + ".sm-rg-chipbtn"),
  fold: vis(RG + ".sm-rg-fold"), row: (name) => vis(".sm-rg .sm-rg-cathead, .sm-rg .sm-rg-row", new RegExp("^\\s*" + name)),
  check: (name) => vis(RG + `[aria-label="Use ${name}"]`), group: (name) => vis(RG + `button[aria-label="Color for ${name}"]`),
  btn: (name) => vis(RG + "button", new RegExp("^" + name)), opt: (re) => vis(".sm-ui-opt", re),
  namer: vis(".sm-rg-namer"), count: vis(".sm-rg-namer-head span"), name: vis(".sm-rg-namer input"), cat: vis(".sm-rg-namer .sm-rg-catbtn"),
  add: vis(".sm-rg-namer button", /^Add ROI$/), legend: (name) => vis(RG + ".sm-emb-legend-row", new RegExp("^" + name)), counted: vis(RG + ".sm-emb-legend-sel"),
  stage: () => [...document.querySelectorAll(".sm-rg canvas")].find((e) => e.offsetParent && e.width > 300)?.parentElement,
};
// Where an image pixel of CRC_27 is on the page: the map, or the image under it, with or without the legend beside it.
const place = ([x, y]) => {
  const overlay = UI.mode("Image overlay")()?.getAttribute("aria-checked") === "true", key = shown(document.querySelector(".sm-rg .sm-emb-legend"));
  const [l, t, w] = overlay ? [key ? 582 : 712, 204, 876] : [key ? 618 : 748, 239, 804]; return [l + (x * w) / 2064, t + (y * w) / 2064];
};
const on = (p) => Object.assign(() => place(p), { point: true });
// a box over part of the map (image pixels), for a ring
const spot = (id, x0, y0, x1, y1) => () => { const s = UI.stage(), o = s.getBoundingClientRect(), [a, b] = place([x0, y0]), [c, d] = place([x1, y1]); return over(s, "pv-sp-" + id, a - o.left, b - o.top, c - a, d - b); };

// a box over part of the map as it is on the page, for an image that lies elsewhere than CRC_27
const box = (id, l, t, r, b) => () => { const s = UI.stage(), o = s.getBoundingClientRect(); return over(s, "pv-bx-" + id, l - o.left, t - o.top, r - l, b - t); };

// The outlines of this video (image pixels). BIG and the one at the right edge were drawn in the viewer (seed.py).
const ROUND = [[1319.9, 1158.7], [1349.0, 1198.4], [1355.1, 1260.3], [1343.5, 1305.2], [1307.4, 1348.4], [1245.1, 1389.3], [1198.7, 1397.1], [1148.7, 1376.2], [1103.6, 1337.0], [1092.7, 1310.0], [1113.3, 1275.7], [1243.5, 1201.8], [1289.4, 1158.1]];
const STRIP = [[116.9, 1825.2], [414.4, 1799.5], [439.2, 1876.5], [376.7, 1989.4], [256.6, 1951.4], [35.7, 1970.2], [5.6, 1874.5]];
let MAGIC = [[451.7, 218.6], [493.4, 219.0], [541.7, 229.7], [573.8, 243.6], [596.2, 261.8], [603.1, 273.9], [607.0, 288.3], [605.8, 322.9], [596.1, 352.3], [578.7, 373.2], [567.1, 380.0], [546.4, 385.6], [522.2, 385.6], [506.8, 382.5], [478.7, 368.8], [449.2, 341.0], [427.0, 305.8], [421.9, 290.5], [419.2, 266.6], [422.7, 242.8], [429.0, 231.0], [438.7, 222.9]];       // what Magic select found (take 30)
const FILE = "{\"type\":\"FeatureCollection\",\"features\":[{\"type\":\"Feature\",\"id\":\"00000000-0000-4000-8000-000000000001\",\"geometry\":{\"type\":\"Polygon\",\"coordinates\":[[[557.0,421.6],[583.4,412.0],[594.8,410.5],[613.9,413.8],[628.1,425.8],[646.7,466.8],[657.3,483.7],[669.5,497.2],[705.8,520.0],[756.3,541.3],[764.3,551.2],[764.1,563.8],[742.4,597.1],[738.3,606.1],[734.8,624.1],[737.8,642.3],[751.5,670.8],[756.3,693.8],[755.9,720.6],[750.5,751.0],[711.5,894.8],[699.9,912.0],[684.1,922.2],[674.6,924.8],[652.5,924.7],[616.7,913.6],[592.0,899.3],[566.7,879.5],[542.0,855.4],[522.0,830.9],[500.6,793.2],[492.0,767.5],[484.4,726.1],[482.4,664.3],[487.4,596.6],[499.0,506.8],[508.6,474.6],[523.8,448.7],[533.5,438.1],[557.0,421.6]]]},\"properties\":{\"objectType\":\"annotation\",\"name\":\"Lumen 1\",\"classification\":{\"name\":\"Lumen\",\"color\":[230,57,155]}}},{\"type\":\"Feature\",\"id\":\"00000000-0000-4000-8000-000000000002\",\"geometry\":{\"type\":\"Polygon\",\"coordinates\":[[[980.6,853.6],[1016.8,829.2],[1058.8,811.2],[1106.6,799.7],[1150.6,797.5],[1185.8,806.1],[1212.1,824.6],[1227.4,847.0],[1231.6,872.6],[1225.4,899.2],[1210.8,922.7],[1187.6,943.1],[1161.9,956.2],[1136.6,960.0],[1087.5,953.9],[991.9,954.7],[978.0,953.1],[956.9,946.1],[949.8,940.7],[942.3,926.0],[943.0,907.7],[949.6,889.5],[962.2,871.4],[980.6,853.6]]]},\"properties\":{\"objectType\":\"annotation\",\"name\":\"Lumen 2\",\"classification\":{\"name\":\"Lumen\",\"color\":[230,57,155]}}},{\"type\":\"Feature\",\"id\":\"00000000-0000-4000-8000-000000000003\",\"geometry\":{\"type\":\"Polygon\",\"coordinates\":[[[352.9,1035.5],[369.5,1031.4],[399.2,1029.7],[424.3,1036.4],[444.8,1051.6],[460.7,1075.3],[475.6,1114.3],[479.6,1140.5],[478.8,1166.9],[476.6,1180.2],[468.6,1202.1],[456.0,1218.0],[447.9,1223.7],[428.2,1230.5],[404.8,1231.0],[392.9,1228.7],[368.5,1219.0],[343.5,1202.4],[317.9,1179.1],[290.9,1142.8],[285.9,1131.2],[281.6,1108.7],[282.4,1097.8],[289.7,1077.2],[303.8,1060.0],[313.5,1052.6],[352.9,1035.5]]]},\"properties\":{\"objectType\":\"annotation\",\"name\":\"Lumen 3\",\"classification\":{\"name\":\"Lumen\",\"color\":[230,57,155]}}},{\"type\":\"Feature\",\"id\":\"00000000-0000-4000-8000-000000000004\",\"geometry\":{\"type\":\"Polygon\",\"coordinates\":[[[834.8,1000.2],[855.8,996.2],[872.1,998.1],[883.9,1006.1],[888.0,1012.3],[892.9,1029.2],[894.2,1059.6],[891.7,1082.2],[882.7,1119.5],[882.5,1130.8],[885.7,1140.5],[892.4,1148.6],[916.1,1159.8],[933.2,1163.1],[998.9,1165.7],[1017.6,1167.8],[1047.0,1175.1],[1065.7,1186.5],[1071.2,1193.7],[1073.9,1209.6],[1065.6,1222.7],[1057.3,1228.3],[1032.5,1237.2],[940.5,1253.1],[839.1,1276.9],[813.4,1278.0],[802.8,1276.2],[786.1,1267.7],[775.4,1252.7],[765.0,1225.7],[761.0,1206.0],[755.8,1144.2],[750.6,1127.3],[735.6,1099.4],[735.1,1084.8],[747.2,1060.2],[773.3,1033.7],[803.0,1013.3],[834.8,1000.2]]]},\"properties\":{\"objectType\":\"annotation\",\"name\":\"Lumen 4\",\"classification\":{\"name\":\"Lumen\",\"color\":[230,57,155]}}},{\"type\":\"Feature\",\"id\":\"00000000-0000-4000-8000-000000000005\",\"geometry\":{\"type\":\"Polygon\",\"coordinates\":[[[755.1,239.6],[785.3,226.7],[810.9,221.1],[821.9,221.1],[840.6,226.7],[848.2,232.2],[865.5,255.0],[878.8,288.6],[881.3,306.8],[880.4,324.9],[875.8,342.5],[867.5,359.7],[855.5,376.4],[841.3,388.5],[825.1,394.6],[797.5,392.5],[714.6,359.4],[697.3,343.5],[691.4,320.3],[693.8,300.8],[697.4,291.1],[709.7,272.5],[718.5,263.8],[755.1,239.6]]]},\"properties\":{\"objectType\":\"annotation\",\"name\":\"Lumen 5\",\"classification\":{\"name\":\"Lumen\",\"color\":[230,57,155]}}}]}";

const press = (e) => { if (!e) return false; ["pointerdown", "mousedown", "pointerup", "mouseup", "click"].forEach((k) => e.dispatchEvent(new (k[0] === "p" ? PointerEvent : MouseEvent)(k, { bubbles: true, cancelable: true }))); return true; };
const pressed = (t) => () => press(typeof t === "function" ? t() : document.querySelector(t));
// work done unfilmed at the start of a take: each step is tried until it answers true, then the next; for a `wait` cue
const drive = (...steps) => { let i = 0, rest = 0; return () => { if (rest-- > 0) return false; if (i < steps.length) { if (steps[i]()) { i++; rest = 10; } return false; } return true; }; };
const NB = () => location.pathname.split("/").pop();
// the sheet, open on an image and colored, as the take before left it
const typeIn = (sel, text) => () => { const e = typeof sel === "function" ? sel() : document.querySelector(sel); if (!e) return false; e.focus(); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(e, text); e.dispatchEvent(new Event("input", { bubbles: true })); return true; };
const enter = () => { const e = document.activeElement; ["keydown", "keyup"].forEach((k) => e.dispatchEvent(new KeyboardEvent(k, { key: "Enter", bubbles: true, cancelable: true }))); return true; };
const colored = () => /celltypes/.test(UI.color()?.textContent || "") && !!UI.legend("Immune")() && !busy();
const colorList = () => (document.activeElement?.getAttribute("aria-label") === "Search columns and markers" ? document.activeElement : null);     // the color menu, open
const opened = [() => !!UI.open(), pressed(UI.open), () => !!UI.row("Lumen")(), () => !!UI.stage(), pressed(UI.color), () => !!colorList(), typeIn(colorList, "cellt"), enter, colored];
const at2 = (type, [x, y]) => UI.stage().dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, pointerId: 1, isPrimary: true, button: type === "pointermove" ? -1 : 0, buttons: type === "pointerup" ? 0 : 1, clientX: x, clientY: y }));
// an outline drawn with the pencil, off film
// `k`: a hair larger, so it holds the same cells as the one drawn on film (the film's hand is a little rounder)
const grown = (r, k) => { const c = [0, 1].map((i) => (Math.min(...r.map((q) => q[i])) + Math.max(...r.map((q) => q[i]))) / 2); return r.map((q) => q.map((v, i) => c[i] + (v - c[i]) * k)); };
const drawnAs = (ring, k = 1) => [pressed(UI.tool("Freehand")), () => { const s = UI.stage(), own = s.setPointerCapture; s.setPointerCapture = () => {}; const p = grown(ring(), k).map(place);
    at2("pointerdown", p[0]); for (let i = 1; i <= p.length; i++) { const a = p[i - 1], b = p[i % p.length]; for (let k = 1; k <= 4; k++) at2("pointermove", [a[0] + ((b[0] - a[0]) * k) / 4, a[1] + ((b[1] - a[1]) * k) / 4]); } at2("pointerup", p[0]); s.setPointerCapture = own; return true; },
  () => !!UI.add(), pressed(UI.add), () => !UI.namer()];
const unpicked = [pressed(UI.tool("Select")), () => { UI.stage().focus(); UI.stage().dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); return true; }];
const imported = [pressed(UI.import), () => !!UI.drop(), () => { const i = [...document.querySelectorAll('input[type="file"]')].pop(), d = new DataTransfer(); d.items.add(new File([FILE], "CRC_27b.geojson", { type: "application/geo+json" })); i.files = d.files; i.dispatchEvent(new Event("change", { bubbles: true })); return true; },
  () => !!UI.btn("Add 5 ROIs")(), pressed(UI.btn("Add 5 ROIs")), () => /CRC_27b/.test(UI.image()?.textContent || "") && !!UI.row("Lumen")()];
const settled = [() => !busy(), () => !document.querySelector(".sm-toast"), () => true];

// the HUD: "ROIs · <chapter> · k of 5"
const CH = ["", "Open", "Draw", "Import", "Choose and save", "Use them"];
function hud(k, duration, { from = 0.4 } = {}) {
  return { label: "ROIs", from: from - 0.5, to: duration + 5, total: 5, chapters: [[from, CH[k]]], progress: () => k };
}

const ease = (e) => (e < 0.5 ? 4 * e * e * e : 1 - Math.pow(-2 * e + 2, 3) / 2);
// scroll an element as a pure function of time: keys [[t, y]], eased between them
function scrollEl(sel, keys, dur = 0.9) {
  return (s) => {
    const el = document.querySelector(sel);
    if (!el || s < keys[0][0]) return;
    let y = keys[0][1];
    for (let i = 1; i < keys.length && s >= keys[i][0]; i++) y = keys[i - 1][1] + (keys[i][1] - keys[i - 1][1]) * ease(Math.min(1, (s - keys[i][0]) / dur));
    if (Math.abs(el.scrollTop - y) > 0.4) el.scrollTop = y;
  };
}
const START = [0.02, { do: "wait", until: () => !!UI.open(), label: "the notebook", max: 200 }];
const AWAY = [1700, 1000];                                                                  // where the cursor rests: no hover card there
// a press at T: the cursor sets off before it; `until`: what the page must show before the take goes on
const at = (T, sel, move = 0.7, until = null, label = "") => [...PV.tap(T - move - 0.3, sel, { move, ring: !sel.point }), ...(until ? [[T + 0.1, { do: "wait", until, label, max: 400 }]] : [])];
const ring = (t, sel, dur = 1.8) => [t, { do: "ring", sel, dur, focus: false }];
const move = (t, to, dur = 0.7) => [t, { do: "move", to, dur }];
const from = (ready, x = 900, y = 760) => [START, [0.03, { do: "wait", until: ready, label: "ROIs", max: 400 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [x, y], dur: 0.05 }]];

// the notebook under the sheet: its last card, in view
const lastCard = (tool) => () => [...document.querySelectorAll(".sm-cell[data-cell]")].filter((e) => e.offsetParent).pop();
const inView = (block = "center") => () => { const c = lastCard()(); if (!c) return false; c.scrollIntoView({ block }); return true; };
const page = () => { let e = lastCard()(); while (e && !(e.scrollHeight > e.clientHeight + 40 && /auto|scroll/.test(getComputedStyle(e).overflowY))) e = e.parentElement; return e; };
// ease the notebook until its last card is in the middle, from T on
const glide = (T, dur = 1.2, block = 0.5) => { let a = null, b = null; return (s) => { if (s < T) { a = null; return; } const p = page(); if (!p) return; if (a === null) { a = p.scrollTop; const c = lastCard()().getBoundingClientRect(), r = p.getBoundingClientRect(); b = Math.max(0, Math.min(p.scrollHeight - p.clientHeight, a + c.top - r.top - Math.max(20, (r.height - c.height) * block))); } if (s < T + dur + 0.1) p.scrollTop = a + (b - a) * ease(Math.min(1, (s - T) / dur)); }; };
