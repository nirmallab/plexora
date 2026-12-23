// Signed in: the device asking (macOS computer, Plexora and SCIMAP Pro, the account).
// Approve is a real click on the local portal; "Device connected". Narration d05, d06.
PV.story({
  duration: 7.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 7.0, 0),
  captions: [[0.2, 6.8, "account.biocognia.com"]],
  screenPoses: { CARD: [960, 390, 1.5] },
  screenCam: [[0, "CARD"], [7.0, "CARD"]],
  voice: [[0.3, "d05"], [4.6, "d06"]],
  cues: [
    [0.1, { do: "cursor", show: true }],
    [0.4, { do: "ring", sel: "dl", dur: 2.6, focus: false }],
    ...PV.tap(2.9, UI.approve, { move: 0.8 }),
  ],
});
