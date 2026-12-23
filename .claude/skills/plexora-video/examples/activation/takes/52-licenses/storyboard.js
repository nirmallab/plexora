// On a computer with internet: account.biocognia.com, Licenses & devices. Each seat's
// "Offline licence file" fold takes its own product's report; Get licence file saves the
// .bioc (the local portal answers for real). Narration f05-f08.
const fp = "../../capture/fp.json", dev = "../../capture/device.json";
PV.story({
  duration: 21.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 21.6, 0),
  captions: [[0.2, 6.8, "account.biocognia.com"]],
  screenPoses: { SEATS: [1076, 280, 1.45], P: [1076, 330, 1.55], S: [1076, 560, 1.55] },
  screenCam: [[0, "F"], [1.0, "F"], [1.8, "SEATS"], [7.0, "SEATS"], [7.7, "P"], [15.4, "P"], [16.2, "S"], [21.6, "S"]],
  voice: [[0.4, "f05"], [7.4, "f06"], [12.6, "f07"], [16.2, "f08"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [2.4, { do: "ring", sel: UI.seatCard(0), dur: 2.0, focus: false }],
    [3.6, { do: "ring", sel: UI.seatCard(1), dur: 2.0, focus: false }],
    ...PV.tap(7.6, UI.fold(0), { move: 0.9 }),
    [9.6, { do: "move", to: UI.reportBox(0), dur: 0.8 }],
    [10.4, { do: "press" }],
    [10.6, { do: "files", sel: UI.report(0), paths: [fp] }],
    ...PV.tap(12.6, UI.getFile(0), { move: 0.7 }),
    [13.8, { do: "ring", sel: UI.flash, dur: 1.6, focus: false }],
    ...PV.tap(16.2, UI.fold(1), { move: 0.9 }),
    [17.9, { do: "move", to: UI.reportBox(1), dur: 0.7 }],
    [18.6, { do: "press" }],
    [18.8, { do: "files", sel: UI.report(1), paths: [dev] }],
    ...PV.tap(19.6, UI.getFile(1), { move: 0.6 }),
  ],
});
