// The cell types on the tissue: tumor glands, blue and purple, and the T cells, macrophages and muscle around them.
// Narration i01 (its end, from the take before) i02 i03. State H, after View in tissue, on CRC_37
const row = (name) => () => [...(document.querySelector('[data-tool-card="cell_explorer"]') || document).querySelectorAll("*")]
  .filter((e) => e.offsetParent && e.textContent.trim().startsWith(name) && /\d/.test(e.textContent) && e.getBoundingClientRect().height < 40 && e.getBoundingClientRect().width > 250).pop();
PV.story({
  duration: 18.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [["Hoechst", "#3a5596", [800, 14000]]]);
    const vc = window.__plexora.viewerControls, l = vc?.activeLayer?.();
    if (l) { h.iv.setLayerOpacity?.(l.name, 0.92); vc.paintLayerOpacity?.(); }
  },
  hud: hud(6, 18.4, { at: "top", from: -1 }),
  screenPoses: { ON: [890, 520, 1.14] },
  screenCam: [[0, "F"], [1.6, "F"], [2.8, "ON"], [18.4, "ON"]],
  imagePoses: { all: [860, 1032, 3500], glands: [1250, 420, 1900], purple: [1000, 330, 1200], stroma: [900, 1050, 1500], out: [860, 1032, 3000] },
  imageCam: [[0, "all"], [1.6, "all"], [4.2, "glands"], [6.8, "purple"], [8.2, "purple"], [10.6, "stroma"], [12.8, "stroma"], [17.6, "out"]],
  voice: [[2.6, "i02"], [13.0, "i03"]],
  cues: [
    [0, { do: "cursor", show: false }],
    [3.6, { do: "ring", sel: row("Epithelial"), dur: 2.0, focus: false }],
    [6.0, { do: "ring", sel: row("Proliferating tumor"), dur: 2.6, focus: false }],
    [9.4, { do: "ring", sel: row("CD4 T cell"), dur: 2.4, focus: false }], [10.2, { do: "ring", sel: row("Macrophage"), dur: 2.0, focus: false }], [10.9, { do: "ring", sel: row("Smooth muscle"), dur: 1.8, focus: false }],
  ],
});
