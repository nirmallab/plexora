// Step 5, end: Sample_02 ("2 / 3") opens with the channels carried
// over (Hoechst, Pan-CK, CD45); SMA comes up; the camera flies
// in to single cells at a gland edge; Pan-CK eases out and CD68 eases in.
// Windows: raw 16-bit, from the image's own percentiles (README).
const HO = ["Hoechst", "#3a5596", [2700, 11500]], CK = ["Pan-CK", "#2ee86b", [2600, 8000]],
      LK = ["CD45", "#ff2b2b", [1700, 3300]];
PV.story({
  duration: 9.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await h.sb.applyLaunchChannels([HO, CK, LK].map(([name, color, range]) => ({ name, color, range })), { silent: true });
  },
  imagePoses: { whole: [1032, 1032, 2150], cells: [1300, 1250, 560] },
  imageCam: [[0, "whole"], [2.6, "whole"], [5.6, "cells"]],
  screenPoses: { NAV: [1480, 330, 1.75] },
  screenCam: [[0, "NAV"], [1.8, "NAV"], [2.8, "F"]],
  voice: [[0.3, "v19b"], [2.8, "v20"]],
  cues: [
    [0.1, { do: "ring", sel: ".dataset-nav-count", dur: 1.2 }],
    // SMA joins: added dark, then its window eases in
    [1.0, { do: "channels", list: [HO, CK, LK, ["SMA", "#22d3ee", [260, 30000]]] }],
    [1.1, { do: "windows", slots: { 3: [260, 750] }, dur: 1.1 }],
    // switch Pan-CK for CD68 in slot 1, easing out and in
    [6.2, { do: "windows", slots: { 1: [2600, 60000] }, dur: 0.6 }],
    [6.85, { do: "channels", list: [HO, ["CD68", "#2ee86b", [500, 30000]], LK, ["SMA", "#22d3ee", [260, 750]]] }],
    [6.95, { do: "windows", slots: { 1: [500, 1600] }, dur: 0.9 }],
  ],
});
