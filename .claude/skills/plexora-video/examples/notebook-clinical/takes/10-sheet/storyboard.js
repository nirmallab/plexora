// What happened to them: the outcomes come in with the patient sheet, in Sample details. Narration b01-b03.
// State N, Prepare data open. The file goes in without its dialog (a dialog cannot be filmed).
const SHEET = ".sm-setup-samples .sm-meta", colOf = (name) => () => [...document.querySelectorAll(SHEET + " .sm-meta-col")].find((e) => e.value === name)?.parentElement;
// a whole column of the sheet, heading and the rows in view
const column = (name) => () => { const g = document.querySelector(SHEET), c = colOf(name)(), o = g.parentElement, a = c.getBoundingClientRect(), b = g.getBoundingClientRect(), p = o.getBoundingClientRect(); let e = document.getElementById("pv-c" + name.length);
  if (!e) { e = document.createElement("div"); e.id = "pv-c" + name.length; o.appendChild(e); o.style.position = "relative"; }
  Object.assign(e.style, { position: "absolute", pointerEvents: "none", left: a.left - p.left + "px", top: b.top - p.top + "px", width: a.width + "px", height: Math.min(b.height, 300) + "px" }); return e; };
// far enough for every new column, the last old one (Side) whole beside the image names
let far = null; const sideways = () => (far ??= Math.max(0, colOf("Side")().offsetLeft - document.querySelector(SHEET + " .sm-meta-key").offsetWidth));
PV.story({
  duration: 32.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 32.6),
  screenPoses: { FOOT: [950, 700, 1.4], SHEET: [960, 420, 1.55], COLS: [1010, 420, 1.6] },
  screenCam: [[0, "F"], [1.6, "F"], [2.6, "FOOT"], [5.0, "FOOT"], [5.8, "SHEET"], [9.0, "SHEET"], [10.2, "COLS"], [32.6, "COLS"]],
  voice: [[0.5, "b01"], [12.0, "b02"], [21.0, "b03"]],
  captions: [[25.2, 31.9, "“Censored”: 1 means it did not happen"]],
  tracks(s) {
    if (s < 5.2) scrollEl(UI.main, [[0, 0], [1.6, scrollTo(vis("button", /^Sample details$/), 700)]], 1.0)(s);
    const g = document.querySelector(SHEET); if (g && s > 9) { const x = sideways() * ease(Math.min(1, Math.max(0, (s - 9.6) / 1.4))); if (Math.abs(g.scrollLeft - x) > 0.4) g.scrollLeft = x; }
  },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1300, 620], dur: 0.05 }],
    ...PV.tap(3.4, vis("button", /^Sample details$/), { move: 0.9 }),
    [4.65, { do: "wait", until: () => !!document.querySelector(SHEET + " .sm-meta-col")?.offsetParent && document.querySelector("main.sm-setup").scrollTop > 100, label: "the sheet", max: 30 }],
    [6.0, { do: "move", to: vis("button", /^Import CSV or Excel/), dur: 1.0 }], [6.9, { do: "ring", sel: vis("button", /^Import CSV or Excel/), dur: 1.5 }],
    [8.2, { do: "files", sel: "main.sm-setup input[type=file]", paths: ["/Users/Shared/PlexoraCompare/patients_outcomes.csv"] }],
    [8.5, { do: "wait", until: () => !!colOf("Recurred")(), label: "imported", max: 30 }],
    [9.2, { do: "move", to: [1360, 700], dur: 1.0 }],
    [14.0, { do: "ring", sel: column("Recurred"), dur: 2.6, focus: false }],
    [17.0, { do: "ring", sel: column("Recurrence days"), dur: 8.0, focus: false }],
  ],
});
