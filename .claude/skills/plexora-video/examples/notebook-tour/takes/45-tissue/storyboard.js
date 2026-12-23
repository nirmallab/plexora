// Step 3, the end: where View in tissue lands (prep view clicked it for real). Sample_01 in
// the viewer, the Cell Explorer colouring every cell by cell_type (Name groups' result), the
// bar "Name groups v1 (cell_type) · on every image of CRC · Back to analysis"; Back to
// analysis is pressed, not sent (it opens the notebook page). Narration g01.
const BAR = () => document.querySelector("button.sm-r-back")?.parentElement;
PV.story({
  duration: 7.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 7.6, 0),
  screenPoses: { LEG: [480, 420, 1.35] },
  screenCam: [[0, "F"], [0.6, "F"], [1.4, "LEG"], [3.0, "LEG"], [3.8, "F"], [7.6, "F"]],
  imagePoses: { whole: [1033, 1033, 2600], near: [1100, 900, 1500] },
  imageCam: [[0, "whole"], [3.4, "whole"], [6.8, "near"]],
  voice: [[0.3, "g01"]],
  cues: [
    [0.1, { do: "cursor", show: true }],
    [1.2, { do: "ring", sel: ".cex-legend", dur: 1.8, focus: false }],
    [3.6, { do: "ring", sel: BAR, dur: 1.2, focus: false }],
    ...PV.tap(4.2, "button.sm-r-back", { move: 1.0, press: true }),
  ],
});
