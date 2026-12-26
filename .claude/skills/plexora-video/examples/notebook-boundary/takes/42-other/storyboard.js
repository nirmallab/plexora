// Another patient: the CD8 T cells are outside. Narration e03. State K1, off film: the cell types on the image
// off film: only the first five types, as the take before left them
const hide = () => { const rows = [...step(EDGE)().querySelectorAll(".sm-emb-legend-row")].filter((r) => r.offsetParent && /^(Immune|Macrophage|Smooth|T cell|Treg|Unknown)/.test(r.textContent.trim()) && !r.classList.contains("is-off"));
  if (rows.length) { const r = rows[0].getBoundingClientRect(); try { rows[0].dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0, clientX: r.left + 60, clientY: r.top + 4 })); } catch (e) { /* no real pointer to capture */ } rows[0].dispatchEvent(new PointerEvent("pointerup", { bubbles: true })); return false; } return true; };
const picked = () => /CRC_34b/.test(UI.side("Image")()?.textContent || "") && imageUp(EDGE)();
const ready = drive(() => !!UI.view("Image overlay")(), pressed(UI.view("Image overlay")), imageUp(EDGE), ...chosen(UI.side("Image"), "CRC_04"), pressed(UI.layer(/^Filled$/)), pressed(UI.seg(/^Cell types$/)), () => /CD8 T cell/.test(step(EDGE)().innerText), hide, () => true);
PV.story({
  duration: 11.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 11.4, { from: -1 }),
  screenPoses: { ALL: [1130, 480, 1.3], IMG: [830, 440, 1.5] },
  screenCam: [[0, "ALL"], [3.4, "ALL"], [4.6, "IMG"], [11.4, "IMG"]],
  voice: [[0.5, "e03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(EDGE), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the cell types", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...PV.tap(0.3, UI.side("Image"), { move: 0.6 }), [1.3, { do: "call", fn: () => vis('input[placeholder="Search values"]')()?.focus() }], [1.4, { do: "type", text: "34b", cps: 8 }], ...PV.tap(2.0, UI.opt("CRC_34b"), { move: 0.5, ring: false }), [3.0, { do: "wait", until: picked, label: "the other patient", max: 90 }], [3.2, { do: "move", to: [1240, 900], dur: 0.7 }],
  ],
});
