// Part 1, chapter 7: which markers. X / Z step through the markers (footer keys);
// the Marker list shows a dot on each gated one (Pan-CK, CD4, PD-L1, CD163, set in
// setup as the earlier takes left them); the technical channels -- Hoechst (DNA),
// AF1 (autofluorescence), Argo550 -- are ringed and left ungated. Narration h01-h02.
const opt = (v) => () => [...document.querySelectorAll(`.marker-combobox-option[data-value="${v}"]`)].find((e) => e.offsetParent !== null);
PV.story({
  duration: 18.0, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    for (const m of ["Pan-CK", "CD4", "PD-L1"]) await UI.gate(h, m, [GATES[m], full(h, m)]);
    await UI.gate(h, "CD163", [GATES.CD163, full(h, "CD163")]);
    await UI.channels(h, [HOECHST, ["CD163", "#ff2b2b", [289, 800]]], 1);
    UI.outlines(h);
    UI.imageCardOpen(false);
  },
  hud: hud(P1, 9, [[0.4, 7, "Which markers"]], 18.0),
  screenPoses: { PANEL: [600, 420, 1.6], LIST: [420, 520, 1.6] },
  screenCam: [[0, "F"], [0.4, "F"], [1.4, "PANEL"], [5.6, "PANEL"], [6.6, "LIST"], [17.4, "LIST"]],
  imagePoses: { haze: [350, 1490, 620] },
  imageCam: [[0, "haze"]],
  voice: [[0.4, "h01"], [5.9, "h02"]],
  // the open list scrolls (eased) to show CD4 .. PD-L1 and back to the top
  tracks(s) {
    const a = opt("Hoechst")(), b = opt("CD4")();
    const box = a && [a.parentElement, a.parentElement?.parentElement].find((e) => e && e.scrollHeight > e.clientHeight + 2);
    if (!box || !b || s < 7.8 || s > 10.9) return;
    const top = b.offsetTop - a.offsetTop;
    const ease = (u) => (u <= 0 ? 0 : u >= 1 ? 1 : u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2);
    box.scrollTop = top * (s < 10.0 ? ease((s - 7.8) / 0.8) : 1 - ease((s - 10.0) / 0.8));
  },
  cues: [
    [0, { do: "cursor", show: true }],
    [1.2, { do: "ring", sel: "#gate_panel_footer", dur: 4.2 }],
    [1.8, { do: "key", key: "x" }],
    [2.7, { do: "key", key: "x" }],
    [3.8, { do: "key", key: "z" }],
    [4.7, { do: "key", key: "z" }],
    // the list, every marker: clear the box first (after the tap's click, ~7.25), or the
    // list narrows to its text when the panel next refreshes its options
    ...PV.tap(6.2, UI.markerInput, { move: 0.8, ring: false }),
    [7.5, { do: "key", key: "Backspace" }],
    // down to the gated markers (a dot on each), then back up
    [8.7, { do: "move", to: opt("CD4"), dur: 0.5 }],
    [9.4, { do: "move", to: opt("PD-L1"), dur: 0.5 }],
    // "Leave out DNA, autofluorescence, and other technical channels, like Hoechst, AF1 and Argo550."
    [11.0, { do: "ring", sel: opt("Hoechst"), dur: 4.0 }],
    [11.0, { do: "move", to: opt("Hoechst"), dur: 0.6 }],
    [11.6, { do: "ring", sel: opt("AF1"), dur: 3.4 }],
    [12.3, { do: "ring", sel: opt("Argo550"), dur: 2.7 }],
    [12.9, { do: "move", to: opt("Argo550"), dur: 0.6 }],
    // pick the marker the shot shows again
    [15.2, { do: "type", text: "CD16", cps: 14 }],
    ...PV.tap(15.9, opt("CD163"), { move: 0.5, ring: false }),
  ],
});
