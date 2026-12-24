// Customize: the same tree, a subtype under Melanocytic cell by its rule, and the library. Narration j01-j03. State G,
// the step's settings opened before the take
const tab = () => [...document.querySelectorAll("#ctb-sTabs button")].find((b) => b.textContent.trim() === "Library");
PV.story({
  duration: 21.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  async setup() {
    step(TYPES)().querySelector(".sm-cog").click();
    for (let i = 0; i < 100 && !vis("#ctb-rCust")(); i++) await new Promise((r) => setTimeout(r, 100));
    document.querySelector(UI.main).scrollTop = 279;
  },
  // the builder has its own panels in both corners: the chapter shows on the opening only
  hud: { ...hud(7, 21.8, { from: 0.4 }), to: 3.6 },
  screenPoses: { HOW: [960, 620, 1.5], BUILD: [1130, 690, 1.42], LIB: [1560, 370, 1.65] },
  screenCam: [[0, "HOW"], [3.4, "HOW"], [4.4, "F"], [5.0, "F"], [6.0, "BUILD"], [13.6, "BUILD"], [14.7, "LIB"], [21.8, "LIB"]],
  voice: [[0.5, "j01"], [5.2, "j02"], [13.7, "j03"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    ...PV.tap(2.1, vis("#ctb-rCust"), { move: 1.0 }),
    ...PV.tap(5.3, UI.node("Melanocytic cell", true), { move: 0.9, ring: false }),
    ...PV.tap(7.0, vis("#ctb-composer button", "Add subtype"), { move: 0.8 }),
    [8.5, { do: "call", fn: () => document.querySelector("#ctb-cIn").focus() }],
    [8.8, { do: "type", text: "Proliferating melanoma: Ki67+", cps: 12 }],
    [11.8, { do: "key", key: "Enter" }],
    ...PV.tap(13.4, "#ctb-bSide", { move: 0.8 }),
    ...PV.tap(15.0, tab, { move: 0.5, ring: false }),
    ...PV.tap(16.3, "#ctb-libName", { move: 0.5, ring: false }),
    [17.3, { do: "type", text: "Skin melanoma", cps: 12 }],
    ...PV.tap(18.6, "#ctb-libSave", { move: 0.5 }),
  ],
});
