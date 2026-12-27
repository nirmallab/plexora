// The regions on the images, and the ROIs step's result. Narration b01. State R0; the sheet is opened and set up off film
TOOL = ROIS;
const sheetBtn = (label) => vis(`button[aria-label="${label}"]`), layer = (name) => vis(".sm-emb-layer", new RegExp("^" + name + "$"));
const counted = () => !/Counting cells/.test(document.querySelector(".sm-main")?.ownerDocument.body.innerText || "") && /130 ROIs/.test(document.body.innerText);
const loaded = (n, still = 0) => () => { still = document.querySelector(".sm-ipick:not(.sm-ipick-arrow)")?.textContent.includes(n) && !/Loading|Reading the cells/.test(document.body.innerText) ? still + 1 : 0; return still > 14; };
const show = (name) => () => { const e = document.querySelector(`button[aria-label="Show ${name}"]`); return !!e && press(e); };
// a channel's color in the list (the same as in the drawn scenes): its swatch, then the color
const swatch = (name) => () => { const r = [...document.querySelectorAll(".channel-slot")].find((e) => e.querySelector(`button[aria-label="Hide ${name}"]`)); return !!r && press(r.querySelector("button.channel-color-swatch")); };
const color = (label) => () => { const e = [...document.querySelectorAll(`.color-swatch-option[title="${label}"]`)].find((x) => x.getBoundingClientRect().width > 0); return !!e && press(e); };
PV.story({
  duration: 19.9, hd: false, fadeIn: 0.35, fadeOut: 0.01,
  hud: hud(1, 19.9),
  screenPoses: { ALL: [960, 540, 1.0], IMG: [1148, 597, 1.22], RES: [950, 480, 1.4] },
  screenCam: [[0, "ALL"], [6.4, "ALL"], [7.6, "IMG"], [14.1, "IMG"], [14.9, "ALL"], [16.2, "ALL"], [17.1, "RES"], [19.9, "RES"]],
  voice: [[0.5, "b01"]],
  tracks: scrollEl(UI.main, [[0, null], [0.2, scrollTo(step(ROIS), 130)]], 0.01),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1000, 480], dur: 0.05 }],
    [0.02, { do: "wait", until: drive(
      pressed(within(ROIS, "button", /^Edit ROIs$/)),
      pressed('button[aria-label*="Choose another image"]'), () => { const e = vis(".sm-ui-opt", /^CRC_04/)(); return !!e && press(e); },
      () => { const e = vis("button.sm-ui-seg-opt", /^Image overlay$/)(); return !!e && press(e); },
      () => { const e = sheetBtn("Channels")(); return !!e && press(e); }, show("Pan-CK"), swatch("Pan-CK"), color("Orange"), show("SMA"), swatch("SMA"), color("Green"), pressed(sheetBtn("Channels")),
      () => { const e = layer("Cells")(); return !!e && press(e); }, counted, loaded("CRC_04")), label: "the sheet", max: 400 }],
    [4.9, { do: "ring", sel: UI.item(/^130 ROIs on 41 images$/), dur: 2.0, focus: false }],
    ...PV.tap(8.6, sheetBtn("Next image"), { move: 0.7 }),
    [9.75, { do: "wait", until: loaded("CRC_05"), label: "the next image", max: 200 }],
    ...PV.tap(11.4, sheetBtn("Next image"), { move: 0.3 }),
    [12.05, { do: "wait", until: loaded("CRC_06"), label: "the one after", max: 200 }],
    ...PV.tap(15.0, sheetBtn("Close ROIs"), { move: 0.6 }),
    [16.1, { do: "move", to: [1500, 900], dur: 0.6 }],
    [17.3, { do: "ring", sel: within(ROIS, ".sm-rg-outcol"), dur: 2.2, focus: false }],
  ],
});
