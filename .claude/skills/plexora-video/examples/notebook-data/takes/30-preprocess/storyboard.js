// Step 2, the Preprocess page: the results folder, Markers, Marker names, Rename, DNA/AF left
// out (Hoechst, AF1), log1p. Rings only. Narration e01-e03, e05-e06.
const S = "main.sm-setup";
const SC = scrollEl(S, [[0, 0], [31.4, 0], [31.6, 2000]], 0.9);
PV.story({
  duration: 40.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 40.0, 0.2),
  tracks(s) { SC(s); },
  async setup() { await openStep("preprocess"); },
  screenPoses: { RES: [830, 440, 1.4], MID: [830, 660, 1.4], DNA: [830, 860, 1.4], LOG: [830, 820, 1.4] },
  screenCam: [[0, "F"], [3.0, "F"], [3.8, "RES"], [10.0, "RES"], [10.8, "MID"], [21.4, "MID"], [22.2, "DNA"], [30.8, "DNA"],
              [31.4, "F"], [32.2, "F"], [33.0, "LOG"], [39.2, "LOG"], [40.0, "LOG"]],
  voice: [[0.3, "e01"], [3.4, "e02"], [10.4, "e03"], [21.8, "e05"], [31.4, "e06"]],
  captions: [[0.5, 3.0, "A CSV table  ·  Preprocess"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [4.0, { do: "ring", sel: row("Results folder"), dur: 2.6, focus: false }],
    [6.8, { do: "move", to: leftOf(() => row("Results folder")()?.querySelector("input"), 200), dur: 0.9 }],
    [7.0, { do: "ring", sel: () => row("Results folder")()?.querySelector("input"), dur: 2.6 }],
    [10.8, { do: "ring", sel: row("Markers"), dur: 2.4, focus: false }],
    [11.0, { do: "move", to: off(() => row("Markers")()?.querySelector("button.sm-kit-select"), 0, 30), dur: 0.8 }],
    [13.6, { do: "ring", sel: row("Marker names"), dur: 3.4, focus: false }],
    [17.6, { do: "move", to: off(() => row("Rename markers")()?.querySelector("button"), 0, 28), dur: 0.8 }],
    [17.8, { do: "ring", sel: () => row("Rename markers")()?.querySelector("button"), dur: 2.4 }],
    [22.4, { do: "ring", sel: row("DNA, autofluorescence"), dur: 3.0, focus: false }],
    [25.8, { do: "move", to: off(() => row("DNA, autofluorescence")()?.querySelector(".sm-ui-switch"), 0, 30), dur: 0.8 }],
    [26.0, { do: "ring", sel: () => row("DNA, autofluorescence")()?.querySelector(".sm-ui-switch")?.parentElement, dur: 2.4 }],
    [28.6, { do: "ring", sel: near("markers analyzed", null, "main.sm-setup"), dur: 2.0 }],
    [32.6, { do: "ring", sel: row("Log-transform"), dur: 3.0, focus: false }],
    [33.0, { do: "move", to: off(() => row("Log-transform")()?.querySelector(".sm-ui-switch"), 0, 30), dur: 0.8 }],
    [36.0, { do: "ring", sel: () => [...(row("Log-transform")()?.querySelectorAll("code, b, strong, span") || [])].find((e) => e.textContent.trim() === "raw"), dur: 2.4 }],
  ],
});
