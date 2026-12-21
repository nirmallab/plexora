// Step 8: the overview map (bottom left of the image). Opened from its lens;
// its box dragged (a real drag), then a click elsewhere on the map. Narration v23.
// UI: button.viewer-mini-map-lens, #viewer_mini_map, .viewer-mini-map-indicator.
const LOOK = [HOECHST, ["AF1", null, null, false], ["CD31", null, null, false],
              ["CD45", "#ff2b2b", [2000, 5200]], ["CD68", null, null, false], ["Pan-CK", "#2ee86b", [200, 3800]]];
const box = () => document.querySelector(".viewer-mini-map-indicator");
const onMap = (fx, fy) => () => {
  const r = document.querySelector("#viewer_mini_map")?.getBoundingClientRect();
  return r ? [r.left + r.width * fx, r.top + r.height * fy] : null;
};
const boxMoved = (dx, dy) => () => {
  const r = box()?.getBoundingClientRect();
  return r ? [r.left + r.width / 2 + dx, r.top + r.height / 2 + dy] : null;
};
PV.story({
  duration: 7.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) { await UI.channels(h, LOOK, 3); },
  hud: hud([[0, 8, "Overview map"]], 7.4),
  screenPoses: { MAP: [686, 690, 1.4] },   // the crop's left edge on the window's: the sidebar whole
  screenCam: [[0, "F"], [0.3, "F"], [1.2, "MAP"]],
  imagePoses: { near: [700, 1350, 820] },
  imageCam: [[0, "near"], [0.05, "free"]],   // free: the map moves the view
  voice: [[0.4, "v23"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.3, "button.viewer-mini-map-lens", { move: 0.9 }),
    ...drag(2.1, box, boxMoved(70, -55), { move: 0.6, carry: 1.0 }),
    ...PV.tap(4.3, onMap(0.78, 0.3), { move: 0.6, ring: false }),
  ],
});
