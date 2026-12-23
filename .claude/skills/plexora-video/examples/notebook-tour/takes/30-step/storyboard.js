// Step 3: add and run a step (scimapCells.js). Clustering is clicked in the left bar and
// becomes a step (it takes the place of Guided's unrun Check quality); its main settings,
// More settings opened; Run clustering (real; the wait cue cuts the ~6 s run); the heatmap
// and its suggested names; then the lines under the plot. Narration d01-d05.
const MAIN = ".sm-main";
const HEADLINE = inStep("Clustering", ".sm-headline");
const SC = scrollEl(MAIN, [[0, 0], [17.0, 0], [17.2, () => {
  const m = document.querySelector(MAIN), e = HEADLINE();
  return e ? m.scrollTop + e.getBoundingClientRect().top - 300 : m.scrollTop;
}]], 0.9);
PV.story({
  duration: 23.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 23.0, 2.4, [[17.0, 23.0]]),
  tracks(s) { SC(s); },
  stepCards: [[0, 2.4, "Step 3", "Add and run a step"]],
  screenPoses: { ADD: [700, 400, 1.35], FORM: [950, 420, 1.45], RES: [950, 560, 1.15], READ: [950, 560, 1.3] },
  screenCam: [[0, "F"], [2.4, "F"], [3.0, "ADD"], [5.2, "ADD"], [6.0, "FORM"], [11.0, "FORM"], [11.6, "RES"],
              [16.8, "RES"], [17.6, "READ"], [21.8, "READ"], [22.6, "F"], [23.0, "F"]],
  voice: [[0.3, "d01"], [4.6, "d02"], [8.6, "d03"], [12.0, "d04"], [17.8, "d05"]],
  captions: [[9.0, 11.0, "Run  ·  ⌘↵"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    ...PV.tap(2.7, UI.tool("cluster"), { move: 0.9 }),
    [4.6, { do: "ring", sel: () => stepEl("Clustering")?.querySelector(".sm-form:not(.sm-more-body)"), dur: 1.6, focus: false }],
    ...PV.tap(5.9, inStep("Clustering", "button.sm-more"), { move: 0.8 }),
    [7.4, { do: "ring", sel: inStep("Clustering", ".sm-more-body"), dur: 1.4, focus: false }],
    ...PV.tap(9.6, UI.btn("Run clustering", ".sm-cell"), { move: 0.7 }),
    [10.9, { do: "wait", until: () => /Done/.test(UI.state("Clustering")()?.textContent || ""), label: "Clustering", max: 180 }],
    // off the step before the result draws under the pointer (a plot's hover label would pop up)
    [10.65, { do: "move", to: [1530, 560], dur: 0.2 }],
    [12.8, { do: "ring", sel: inStep("Clustering", "figure.sm-figure"), dur: 1.6, focus: false }],
    [14.8, { do: "ring", sel: () => [...(stepEl("Clustering")?.querySelectorAll("*") || [])].find((e) => e.children.length === 0 && e.textContent.trim() === "Suggested names"), dur: 1.6 }],
    [18.4, { do: "ring", sel: HEADLINE, dur: 1.6, focus: false }],
    [20.2, { do: "ring", sel: inStep("Clustering", ".sm-result-note.is-warn"), dur: 1.4, focus: false }],
  ],
});
