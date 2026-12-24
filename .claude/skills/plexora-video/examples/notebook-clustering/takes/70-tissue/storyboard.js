// The names on the tissue: the whole section, nests of melanoma, the T cells round them, a vessel between.
// Narration g01 (its end, from the take before). State N, after View in tissue
const row = (name) => () => [...(document.querySelector('[data-tool-card="cell_explorer"]') || document).querySelectorAll("*")]
  .filter((e) => e.offsetParent && e.textContent.trim().startsWith(name) && /\d/.test(e.textContent) && e.getBoundingClientRect().height < 40 && e.getBoundingClientRect().width > 250).pop();
PV.story({
  duration: 8.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [["Nucleus", "#3a5596", [800, 12000]]]);
    const vc = window.__plexora.viewerControls, l = vc?.activeLayer?.();
    if (l) { h.iv.setLayerOpacity?.(l.name, 0.92); vc.paintLayerOpacity?.(); }
  },
  hud: hud(6, 8.6, { at: "top", from: -1 }),
  screenPoses: { ON: [890, 520, 1.14] },
  screenCam: [[0, "ON"], [8.6, "ON"]],
  imagePoses: { all: [24500, 26500, 40000], nests: [10100, 13500, 5200], edge: [9900, 13000, 3300], vessels: [9500, 11900, 2900] },
  imageCam: [[0, "all"], [0.3, "all"], [2.4, "nests"], [4.6, "edge"], [6.6, "vessels"], [8.6, "vessels"]],
  cues: [
    [0, { do: "cursor", show: false }],
    [0.6, { do: "ring", sel: row("Melanocytic cell"), dur: 1.8, focus: false }],
    [2.4, { do: "ring", sel: row("CD4 T cell"), dur: 2.0, focus: false }], [2.5, { do: "ring", sel: row("CD8 T cell"), dur: 1.9, focus: false }],
    [4.6, { do: "ring", sel: row("Endothelial"), dur: 2.4, focus: false }],
  ],
});
