// The ROI column at work: a subset without the lumens. Narration h01 h04 h05. State R; what it leaves is state U
const ready = drive(() => !!lastCard()(), inView(), () => true, () => true);
const S = (sel, re) => vis(sel, re), subs = () => !!S("button", /^Add a condition$/)();
PV.story({
  duration: 27.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 27.6),
  screenPoses: { CARD: [940, 640, 1.5], ALL: [960, 540, 1.0], COND: [860, 420, 1.6], MAP: [1280, 720, 1.5], NEAR: [1484, 835, 2.2], USE: [640, 720, 1.5] },
  screenCam: [[0, "CARD"], [4.6, "CARD"], [5.3, "ALL"], [6.2, "COND"], [16.2, "COND"], [17.0, "ALL"], [18.0, "MAP"], [18.8, "MAP"], [19.8, "NEAR"], [22.6, "NEAR"], [23.6, "USE"], [26.2, "USE"], [27.6, "ALL"]],
  voice: [[0.4, "h01"], [8.0, "h04"], [18.0, "h05"]],
  cues: [
    ...from(ready, 1200, 640),
    ...at(2.6, last("button", /^\+?\s*Subset$/), 0.8, () => !!last("button", /^Open in Subsets$/)(), "the step"), ...at(4.6, last("button", /^Open in Subsets$/), 0.7, subs, "Subsets"),
    ...at(6.6, S("button", /^Add a condition$/), 0.7, () => !!S(".sbb-kind", /^ROI/)(), "the kinds"), ...at(8.1, S(".sbb-kind", /^ROI/), 0.6, () => !!S(".sbb-row", /^ROI\d/)(), "the columns"),
    ...at(9.2, S(".sbb-row", /^ROI\d/), 0.6, () => !!S(".sbb-valrow", /^Lumen/)(), "the values"), ...at(10.5, S("button.sbb-seg", /^is none of$/), 0.5, () => S("button.sbb-seg", /^is none of$/)()?.classList.contains("is-on"), "none of"), ...at(11.6, S(".sbb-valrow", /^Lumen/), 0.5),
    ring(12.2, S(".sbb-valrow", /^Outside/), 2.6), ...at(15.2, S("button", /^Add the condition$/), 0.8, () => /is not Lumen/.test(document.body.innerText), "the condition"), ...at(16.6, S(".sbb-btn", /^Done$/), 0.7),
    ...at(17.8, S(".sb-map-image"), 0.7), [18.0, { do: "type", text: "CRC_27", cps: 16 }], [18.7, { do: "key", key: "Enter" }], [18.8, { do: "wait", until: () => /on CRC_27(?!b)/.test(document.body.innerText), label: "CRC_27", max: 200 }], move(19.0, [1500, 640], 0.7),
    ring(19.4, S(".sb-map"), 2.4), ...at(24.6, S(".sb-use"), 1.0, () => /203K cells/.test(document.body.innerText) && !S(".sb-map")(), "in use"),
  ],
});
