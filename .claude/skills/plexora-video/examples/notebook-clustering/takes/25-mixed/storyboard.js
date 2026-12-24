// Before and after the correction, each cell in its sample's colour. Narration b08. State B1, the correction open
const plots = () => [...step(BATCH)().querySelectorAll("canvas")].filter((e, i, all) => e.offsetParent && e.getBoundingClientRect().width > 300 && all.findIndex((o) => o.parentElement === e.parentElement) === i);
PV.story({
  duration: 11.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 11.0, { from: -1 }),
  screenPoses: { BOTH: [950, 640, 1.72] },
  screenCam: [[0, "BOTH"], [11.0, "BOTH"]],
  voice: [[0.5, "b08"]],
  tracks: scrollEl(UI.main, [[0, 40]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 700], dur: 0.05 }],
    [3.6, { do: "move", to: beside(() => plots()[0], -20, 60), dur: 1.0 }],
    [4.5, { do: "ring", sel: UI.part("pv-s1", () => plots()[0].parentElement, 0.32, 0.03, 0.64, 0.42), dur: 3.0, focus: false }],
    [7.9, { do: "ring", sel: UI.part("pv-s2", () => plots()[1].parentElement, 0.06, 0.14, 0.93, 0.84), dur: 2.6, focus: false }],
    [7.2, { do: "move", to: [1505, 700], dur: 1.0 }],
  ],
});
