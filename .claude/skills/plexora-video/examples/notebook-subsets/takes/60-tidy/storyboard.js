// Rename, copy, delete; a group dragged to another parent, and undone. Narration g01. State S4 (nothing kept)
const ready = opened("In the tumor", { image: "CRC_34b" });
const inside = (name, fx, fy) => () => { const r = UI.node(name)().getBoundingClientRect(); return [r.left + r.width * fx, r.top + r.height * fy]; };
PV.story({
  duration: 17.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 17.4),
  screenPoses: { TREE: [1200, 648, 1.25] }, screenCam: [[0, "TREE"], [17.4, "TREE"]],
  voice: [[0.5, "g01"]],
  cues: [
    ...from(ready, 1400, 860),
    ...at(1.6, UI.dots("In the tumor"), 0.8, UI.menu(/^Rename/), "the menu"), ring(2.0, UI.menu(/^Rename/), 0.7), ring(2.9, UI.menu(/^Duplicate/), 0.7), ring(3.7, UI.menu(/^Delete/), 0.8),
    ...at(5.0, UI.inNode("In the tumor", ".sb-name"), 0.6), move(5.9, inside("In the tumor", 0.3, 0.5), 0.7), [6.9, { do: "down" }], move(7.0, inside("In the tumor", 0.36, 0.25), 0.4), move(7.5, inside("T cells", 0.45, 0.6), 1.3), [9.2, { do: "up" }],
    [9.3, { do: "wait", until: () => { const a = UI.node("In the tumor")(), t = a?.textContent || ""; return a && !/…/.test(t) && UI.node("PD-1 positive")().getBoundingClientRect().left !== a.getBoundingClientRect().left; }, label: "moved", max: 200 }], move(9.6, [1480, 700], 0.6),
    ring(10.2, UI.inNode("In the tumor", ".sb-count"), 3.2), ...at(14.6, UI.undo, 0.9), move(15.2, [1480, 560], 0.7),
  ],
});
