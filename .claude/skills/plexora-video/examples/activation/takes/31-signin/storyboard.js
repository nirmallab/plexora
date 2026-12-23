// The portal in the browser, signed out: sign in with your email (Send sign-in link is
// pressed, not sent; the link it mails is not part of the video). Narration d04.
PV.story({
  duration: 5.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 5.0, 0),
  captions: [[0.2, 4.8, "account.biocognia.com"]],
  screenPoses: { FORM: [960, 320, 1.45] },
  screenCam: [[0, "FORM"], [5.0, "FORM"]],
  voice: [[0.3, "d04"]],
  cues: [
    [0.1, { do: "cursor", show: true }],
    ...PV.tap(0.4, UI.email, { move: 0.7 }),
    [1.5, { do: "type", text: "alex@example.org", cps: 15 }],
    ...PV.tap(3.0, UI.sendLink, { move: 0.7, press: true }),
  ],
});
