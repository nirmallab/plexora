// Batch correction: added by its button, run on every marker but the background ones. Narration b04-b07. State A1
const row = (label) => () => {
  const l = [...step(BATCH)().querySelectorAll(".sm-form-label")].find((e) => e.offsetParent && e.textContent.trim().startsWith(label)); if (!l) return null;
  let e = document.getElementById("pv-row"); if (!e) { e = document.createElement("div"); e.id = "pv-row"; l.offsetParent.appendChild(e); }
  Object.assign(e.style, { position: "absolute", pointerEvents: "none", left: l.offsetLeft - 6 + "px", top: l.offsetTop - 1 + "px", width: "600px", height: l.offsetHeight + 2 + "px" }); return e;
};
PV.story({
  duration: 23.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 23.6),
  screenPoses: { SET: [950, 480, 1.7], PICK: [1010, 700, 1.6] },
  screenCam: [[0, "SET"], [8.8, "SET"], [9.9, "PICK"], [18.2, "PICK"], [19.2, "SET"], [23.6, "SET"]],
  voice: [[0.5, "b04"], [7.6, "b05"], [14.5, "b06"], [19.5, "b07"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(1.0, vis("button", /^Run batch correction before/), { move: 1.0, ring: false }),
    [3.2, { do: "wait", until: () => !!within(BATCH, "button", /^Choose$/)(), label: "step added", max: 30 }],
    [3.3, { do: "move", to: [1505, 700], dur: 0.9 }],
    [7.4, { do: "ring", sel: row("Markers"), dur: 1.9, focus: false }],
    ...PV.tap(8.6, within(BATCH, "button", /^Choose$/), { move: 0.8, ring: false }),
    [11.0, { do: "move", to: [1505, 760], dur: 1.0 }],
    ...PV.tap(17.6, within(BATCH, "button", /^Choose$/), { move: 0.8, ring: false }),
    ...PV.tap(20.2, within(BATCH, "button", /^Run batch correction$/), { move: 0.9 }),
  ],
});
