// From quality control to the Gate step, and on to the image. Narration b01 b02. State A
const has = (t) => () => [...document.querySelectorAll(".sm-cell *")].filter((e) => e.offsetParent && e.textContent.includes(t) && e.getBoundingClientRect().height < 40).pop();
PV.story({
  duration: 15.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 15.6),
  screenPoses: { PASS: [960, 560, 1.6], TOOL: [560, 420, 1.6], GO: [960, 560, 1.45] },
  screenCam: [[0, "F"], [1.0, "F"], [2.0, "PASS"], [4.6, "PASS"], [5.6, "TOOL"], [7.2, "TOOL"], [8.2, "F"], [9.2, "F"], [10.2, "GO"], [15.6, "GO"]],
  voice: [[0.5, "b01"], [8.8, "b02"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [2.2, { do: "ring", sel: has("358,971 cells"), dur: 2.0 }],
    [2.0, { do: "move", to: has("358,971 cells"), dur: 0.9 }],
    ...PV.tap(5.2, UI.tool("gate"), { move: 1.0 }),
    [8.0, { do: "move", to: [900, 700], dur: 0.9 }],
    [11.0, { do: "ring", sel: UI.gateOnImage, dur: 1.6 }],
    ...PV.tap(12.8, UI.gateOnImage, { move: 1.0, press: true }),
  ],
});
