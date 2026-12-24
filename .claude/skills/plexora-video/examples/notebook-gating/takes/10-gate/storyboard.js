// From quality control to the Gate step, and on to the image. Narration b01 b02. State A, every step folded
// Prepare data's line: the images, the cells, the markers
const line = () => [...document.querySelectorAll(".sm-cell *")].filter((e) => e.offsetParent && /projects joined/.test(e.textContent) && e.getBoundingClientRect().height < 40).pop();
PV.story({
  duration: 16.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 16.0),
  screenPoses: { PASS: [960, 420, 1.6], TOOL: [560, 420, 1.6], GO: [960, 520, 1.45] },
  screenCam: [[0, "F"], [1.0, "F"], [2.0, "PASS"], [5.6, "PASS"], [6.6, "TOOL"], [8.4, "TOOL"], [9.4, "GO"], [16.0, "GO"]],
  voice: [[0.5, "b01"], [9.4, "b02"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [3.6, { do: "ring", sel: line, dur: 2.0, focus: false }],
    [3.0, { do: "move", to: line, dur: 0.9 }],
    ...PV.tap(6.2, UI.tool("gate"), { move: 1.0 }),
    [9.0, { do: "move", to: [900, 700], dur: 0.9 }],
    ...PV.tap(13.2, UI.gateOnImage, { move: 1.0, press: true }),
  ],
});
