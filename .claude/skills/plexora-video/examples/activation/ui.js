// Shared by every take of the activation video (stage_take.sh puts it in front of each
// take's storyboard): the targets in Plexora's Settings, SCIMAP Pro's card, the portal and
// the scenes, the HUD, and small helpers. A target is a selector, or a function returning
// an element or a page point [x, y] (pv.js centreOf).

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));

const UI = {
  // ---- Plexora: home, File menu, Settings
  fileMenu: "#navbarFileDropdown",
  settingsItem: "#nav_settings",
  rail: '#settings_rail [data-section="license"]',
  account: "#settings_account",
  plan: "#settings_license_card",
  planName: "#settings_license_plan",
  facts: "#settings_license_facts",
  meta: "#settings_license_meta",
  add: ".license-add",
  tab: (mode) => `.license-switch-option[data-license-mode="${mode}"]`,     // connect | key | file
  key: "#settings_license_key",
  activate: "#settings_license_activate",
  connect: "#settings_license_connect",
  codeBox: "#settings_license_connect_box",
  fileHelp: '.license-mode[data-license-mode="file"] .license-help-lead',
  drop: ".license-drop",
  fileInput: "#settings_license_file",
  install: "#settings_license_install",
  // ---- SCIMAP Pro's card (plugins/scimap/static/scimapSettingsLicence.js)
  smp: "#settings_scimap_card",
  smpKey: '#settings_scimap_card [data-part="key"]',
  smpActivate: '#settings_scimap_card [data-part="activate"]',
  smpFileButton: "#settings_scimap_card .license-product-file",
  smpFileInput: '#settings_scimap_card input[data-part="file"]',
  // ---- the portal (biocognia-platform: routes/portal.tsx, routes/portal/licenses.tsx)
  email: 'input[name="email"]',
  sendLink: "#signin button[type=submit], #signin .door-submit",
  facts2: ".door-facts, dl",
  approve: 'button[data-action="/portal/api/activation/approve"]',
  seatCard: (i) => () => document.querySelectorAll(".p-lic")[i],             // 0 Plexora Pro, 1 SCIMAP Pro (Your licences)
  fold: (i) => () => document.querySelectorAll("button.p-more")[i],
  foldBody: (i) => () => document.querySelectorAll(".p-offline-body")[i],
  report: (i) => `input[type=file][name=report] >> nth=${i}`,             // a Playwright selector (files cue)
  reportBox: (i) => () => document.querySelectorAll("input[type=file][name=report]")[i]?.closest(".field"),
  getFile: (i) => () => document.querySelectorAll(".p-offline-body")[i]?.querySelector("button[type=submit], button"),
  flash: "#flash",
};

// the HUD: one chapter per take, "k of 5"
function hud(k, duration, from = 0.4) {
  return { label: "Activate", from: from - 0.5, to: duration + 5, total: 5,
           chapters: [[from, CH[k]]], progress: () => k };
}
const CH = ["", "Copy your key", "Settings", "Sign in", "Command line", "Offline file"];

// window scroll as a pure function of time: keys [[t, y], ...], eased between them
function scroll(keys, dur = 0.7) {
  return (s) => {
    let y = keys[0][1];
    for (let i = 1; i < keys.length; i++) {
      const [t, to] = keys[i], from = keys[i - 1][1];
      if (s <= t) break;
      const e = Math.min(1, (s - t) / dur);
      y = from + (to - from) * (e < 0.5 ? 4 * e * e * e : 1 - Math.pow(-2 * e + 2, 3) / 2);
    }
    const max = document.documentElement.scrollHeight - window.innerHeight;
    window.scrollTo(0, Math.max(0, Math.min(max, y)));
  };
}

// a paste: the field's value set as a paste sets it (an input event), with the keycap
function paste(t, sel, text) {
  return [
    [t, { do: "key", key: "Shift", cap: "⌘+V" }],
    [t + 0.05, { do: "call", fn: () => {
      const el = typeof sel === "function" ? sel() : document.querySelector(sel);
      el.focus();
      el.value = text;
      el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertFromPaste", data: text }));
    } }],
  ];
}

const KEY_PLX = "BIOC-7Q2M-K4TD-9WXP-3HNA";
const KEY_SMP = "BIOC-R8VN-2HCF-6JTK-Q5ME";
