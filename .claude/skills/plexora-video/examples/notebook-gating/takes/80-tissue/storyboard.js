// The cell types on the tissue: the whole section, then nests of melanoma with T cells along their edge and vessels
// between. Narration i01 (its end, from the take before) i02 i03. State G, after View in tissue
const row = (name) => () => [...(document.querySelector('[data-tool-card="cell_explorer"]') || document).querySelectorAll("*")]
  .filter((e) => e.offsetParent && e.textContent.trim().startsWith(name) && /\d/.test(e.textContent) && e.getBoundingClientRect().height < 40 && e.getBoundingClientRect().width > 250).pop();
PV.story({
  duration: 18.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [["Nucleus", "#3a5596", [800, 12000]]]);
    const vc = window.__plexora.viewerControls, l = vc?.activeLayer?.();
    if (l) { h.iv.setLayerOpacity?.(l.name, 0.92); vc.paintLayerOpacity?.(); }
  },
  hud: hud(6, 18.6, { at: "top", from: -1 }),
  screenPoses: { ON: [890, 520, 1.14] },
  screenCam: [[0, "F"], [2.0, "F"], [3.2, "ON"], [18.6, "ON"]],
  imagePoses: { all: [24500, 26500, 52000], nests: [10100, 13500, 5200], edge: [9900, 13000, 3300], vessels: [9500, 11900, 2900], out: [9900, 13600, 6800] },
  imageCam: [[0, "all"], [0.9, "all"], [3.6, "nests"], [6.2, "edge"], [8.6, "edge"], [11.4, "vessels"], [12.6, "vessels"], [17.8, "out"]],
  voice: [[3.0, "i02"], [12.8, "i03"]],
  cues: [
    [0, { do: "cursor", show: false }],
    [3.3, { do: "ring", sel: row("Melanocytic cell"), dur: 2.2, focus: false }],
    [6.0, { do: "ring", sel: row("CD4 T cell"), dur: 2.6, focus: false }], [6.4, { do: "ring", sel: row("CD8 T cell"), dur: 2.2, focus: false }],
    [9.4, { do: "ring", sel: row("Endothelial"), dur: 2.4, focus: false }],
  ],
});
