// Step 3, continued. The AnnData notebook opens on its steps (not the setup): the first-time
// chooser, if it is still up, is answered (Custom) before frame 0. Prepare data's own button opens the setup on
// Columns: What the file says; only positions and the image column are asked. Next to Preprocess
// (read as it is), Next to Review (Output: written into this file), Prepare data (real; the wait
// cue cuts the run). Narration h03-h07.
PV.story({
  duration: 40.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 40.0, 0.2),
  async setup() { await chooseCustom(); },
  screenPoses: { STEP: [950, 280, 1.5], SAYS: [830, 470, 1.4], MAP: [830, 560, 1.4], OUT: [1280, 560, 1.6] },
  screenCam: [[0, "F"], [0.4, "F"], [1.2, "STEP"], [4.0, "STEP"], [4.6, "F"], [5.0, "F"], [5.6, "SAYS"], [10.8, "SAYS"],
              [11.4, "MAP"], [17.4, "MAP"], [18.0, "F"], [26.2, "F"], [26.8, "OUT"], [35.2, "OUT"], [35.8, "F"], [40.0, "F"]],
  voice: [[0.3, "h03"], [4.4, "h04"], [11.3, "h05"], [18.9, "h06"], [26.3, "h07"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [1.0, { do: "ring", sel: UI.step("Prepare data"), dur: 1.4, focus: false }],
    ...PV.tap(2.2, UI.prepBtn, { move: 0.9 }),
    [3.6, { do: "wait", until: () => !!document.querySelector("main.sm-setup [data-guide^='setup.step:']"), label: "the setup opens", max: 30 }],
    [5.4, { do: "ring", sel: near("What the file says", ".sm-kit-card, section, .sm-setup-note, div"), dur: 4.4, focus: false }],
    [11.6, { do: "ring", sel: UI.map, dur: 2.4, focus: false }],
    [14.2, { do: "ring", sel: UI.role("x"), dur: 1.4 }],
    [15.6, { do: "ring", sel: UI.role("y"), dur: 1.4 }],
    ...PV.tap(17.0, UI.next, { move: 0.8 }),
    [19.6, { do: "ring", sel: () => document.querySelector("main.sm-setup .sm-setup-settings") || document.querySelector("main.sm-setup .sm-setup-step"), dur: 4.0, focus: false }],
    ...PV.tap(24.6, UI.next, { move: 0.8 }),
    [27.0, { do: "ring", sel: () => [...document.querySelectorAll("main.sm-setup section.sm-kit-card")].find((c) => c.textContent.trim().startsWith("Output")), dur: 4.0, focus: false }],
    [27.2, { do: "move", to: [1300, 720], dur: 0.8 }],
    [32.6, { do: "ring", sel: () => [...document.querySelectorAll("main.sm-setup section.sm-kit-card")].find((c) => c.textContent.trim().startsWith("Output"))?.querySelector("button.sm-setup-edit"), dur: 1.8 }],
    ...PV.tap(35.6, vis("main.sm-setup button.sm-setup-go", /Prepare data/), { move: 0.8 }),
    [36.9, { do: "move", to: [1500, 700], dur: 0.3 }],
    [37.0, { do: "wait", until: () => !document.querySelector("main.sm-setup"), label: "Prepare data", max: 180 }],
  ],
});
