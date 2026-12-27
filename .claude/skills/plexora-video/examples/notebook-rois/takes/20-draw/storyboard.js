// Two more: the pencil, the polygon; one in the wrong place, and undo. Narration c01 c02. State V
const ready = drive(...opened, ...settled);
PV.story({
  duration: 30.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 30.4),
  screenPoses: { TOOLS: [1100, 400, 1.5], DRAW: [1130, 700, 1.7], LEFT: [620, 420, 1.5], LOW: [800, 720, 1.5], ALL: [960, 540, 1.0] },
  screenCam: [[0, "TOOLS"], [2.4, "TOOLS"], [3.2, "DRAW"], [12.8, "DRAW"], [13.7, "LEFT"], [16.7, "LEFT"], [17.6, "ALL"], [18.5, "ALL"], [19.2, "LOW"], [23.6, "LOW"], [24.5, "ALL"], [30.4, "ALL"]],
  voice: [[0.4, "c01"], [17.3, "c02"]],
  cues: [
    ...from(ready, 1000, 420),
    ...at(2.2, UI.tool("Freehand"), 0.8), move(2.5, on(ROUND[0]), 0.7), [3.4, { do: "down" }],
    ...[...ROUND.slice(1), ROUND[0]].map((q, i) => move(3.45 + i * 0.17, on(q), 0.165)), [5.75, { do: "up" }], [5.8, { do: "wait", until: () => !!UI.count(), label: "the count", max: 100 }],
    ring(6.1, UI.count, 1.5), ring(7.7, UI.name, 1.0), ring(8.7, UI.cat, 2.6),
    ...at(12.4, UI.add, 0.8, () => !UI.namer(), "added"), move(13.0, [700, 900], 0.8), ring(14.2, UI.row("Lumen"), 2.2),
    ...at(18.4, UI.tool("Polygon"), 0.8), ...[...STRIP, STRIP[0]].flatMap((q, i) => [move(18.9 + i * 0.46, on(q), 0.3), [19.27 + i * 0.46, { do: "click" }]]), [22.7, { do: "wait", until: () => !!UI.add(), label: "closed", max: 60 }],
    ...at(23.9, UI.add, 0.6, () => !UI.namer(), "added"),
    ...at(25.0, UI.tool("Rectangle"), 0.6), move(25.2, on([1480, 1500]), 0.5), [25.75, { do: "down" }], move(25.8, on([1880, 1800]), 0.5), [26.4, { do: "up" }], [26.45, { do: "wait", until: () => !!UI.add(), label: "named", max: 100 }],
    ...at(27.3, UI.add, 0.5, () => !UI.namer(), "added"), move(27.7, [1420, 700], 0.7), [28.5, { do: "key", key: "Meta+z", cap: "⌘ Z" }], [28.6, { do: "wait", until: () => /4 of 4/.test(UI.row("Lumen")().textContent), label: "undone", max: 60 }],
  ],
});
