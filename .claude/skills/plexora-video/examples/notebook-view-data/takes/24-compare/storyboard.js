// Split by repair status, each patient once, tested. Narration c03 c04. State A
const ready = opened("abund", { abund: { show: MARKERS } }, drawn("Ki67"));
const three = (t, a, dur) => ["CD8a", "PD-1", "Ki67"].map((m, i) => ring(t, UI.zone(m, a + i, 0.2, -0.02, 0.8, 0.14), dur));
PV.story({
  duration: 30.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 30.0, { from: -1 }),
  screenPoses: { TOP: [570, 330, 1.7], ROW: [960, 540, 1.0], CD8: [540, 430, 1.75] },
  screenCam: [[0, "TOP"], [10.6, "TOP"], [11.6, "ROW"], [17.0, "ROW"], [18.1, "CD8"], [30.0, "CD8"]],
  voice: [[0.4, "c03"], [17.9, "c04"]],
  cues: [
    ...from(ready),
    ...at(2.6, UI.chip("Split by"), 0.9, () => !!UI.opt(/^MMR/)(), "the columns"),
    ...at(4.8, UI.opt(/^MMR/), 0.7, () => /dMMR/.test(UI.panel("CD8a")()?.textContent || "") && drawn("CD8a")(), "the groups"), move(5.4, [980, 700]),
    ...at(10.2, UI.btn("Compare groups"), 0.8, () => /Each patient once/.test(document.querySelector(".sm-dva").innerText), "compared"), move(11.0, [980, 760]),
    ...["CD8a", "PD-1", "Ki67"].map((m) => ring(12.4, () => [...UI.panel(m)().querySelectorAll("button")].find((e) => /Each patient once/.test(e.textContent)), 2.2)),
    ...three(15.3, "p", 1.8),
    ring(18.5, UI.group("CD8a", 0, { w: 0.42 }), 3.0), ring(23.8, UI.group("CD8a", 0, { w: 0.42 }), 3.4),
  ],
});
