// Runs segquantSidebarController.js in a vm with a stub page and checks when the preview
// patches are drawn over the image, and that Corrections is asked again once a run is added. Prints one line per check that passes; exits 1 on
// the first that fails. test_segquant_preview_overlay.py runs it.
import fs from "node:fs";
import vm from "node:vm";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, "..", "..", "static", "segquantSidebarController.js"), "utf8");
const window = {
  SegquantApi: () => ({}), SegquantPages: { STEPS: ["model", "preview", "run", "review"], render: {} },
  SegquantModels: function () {}, SegquantGrid: function () {}, SegquantEdit: function () { this.sync = () => {}; },
  SegquantTrain: function () { this.open = false; },
};
const ctx = vm.createContext({ window, document: { getElementById: () => null }, localStorage: { setItem() {}, getItem() { return null; } },
  console, setTimeout, clearTimeout, Image: function () {} });
vm.runInContext(src, ctx);
const C = window.SegquantSidebarController;

function make(step) {
  const c = new C({ datasource: "s1" });
  c.state.step = step;
  c.state.previews = [{ key: "k1", region: [0, 0, 100, 100], settingsJson: c.previewKeySettings() }];
  c.images = new Map([["k1", { complete: true, naturalWidth: 100 }]]);
  c.render = () => {};
  let invalidated = 0;
  c.overlay = { invalidate: () => { invalidated += 1; } };
  return { c, invalidations: () => invalidated };
}
function draws(c) {
  let n = 0;
  const g = { save() {}, restore() {}, drawImage() { n += 1; }, strokeRect() { n += 1; }, setLineDash() {} };
  c.drawOverlay({ context: g, px: 1 });
  return n;
}
function check(ok, line) {
  if (!ok) { console.error("FAILED: " + line); process.exit(1); }
  console.log(line);
}

for (const step of ["model", "preview", "run"]) check(draws(make(step).c) > 0, `the previews are drawn on ${step}`);
check(draws(make("review").c) === 0, "nothing of a preview is drawn while Review shows the run's cells");
check(draws(make("measure").c) === 0, "nothing of a preview is drawn on Measure a mask");
{
  const { c, invalidations } = make("preview");
  c.save = () => {}; c.refreshOutputs = () => {};
  c.go("review");
  check(invalidations() > 0 && draws(c) === 0, "going to Review redraws the overlay without the previews");
  c.go("preview");
  check(draws(c) > 0, "going back to Preview draws them again");
}
{
  const c = new C({ datasource: "s1" });
  c.render = () => {}; c.save = () => {};
  const forced = [];
  c.edit = { load: (force) => { forced.push(force); } };
  c.state.job = { id: "j1", state: "done", attached: { state: "attached" } };
  c.poll();
  check(forced.length === 1 && forced[0] === true, "a run just added to the project asks Corrections again");
  c.poll();
  check(forced.length === 1, "and only once");
}
