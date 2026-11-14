// UI audit via CDP: renders each admin page in headless Edge and extracts
// layout/style metrics that reveal concrete UI issues (overflow, tiny fonts,
// radius/spacing inconsistency, contrast). Usage: node scripts/ui-audit.mjs
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { writeFileSync, mkdirSync } from "node:fs";

const EDGE = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const PORT = 9223;
const OUT_DIR = "ui-audit-out";
mkdirSync(OUT_DIR, { recursive: true });
const PROFILE_DIR = `${process.env.TEMP || OUT_DIR}/edge-ui-audit-profile`;

const PAGES = [
  { name: "evalset", url: "http://127.0.0.1:5173/admin/evalset" },
  { name: "eval", url: "http://127.0.0.1:5173/admin/eval" },
  { name: "evaluators", url: "http://127.0.0.1:5173/admin/evaluators" },
  { name: "ops", url: "http://127.0.0.1:5173/admin/ops" },
];

const edge = spawn(EDGE, [
  "--headless",
  "--disable-gpu",
  "--hide-scrollbars",
  `--remote-debugging-port=${PORT}`,
  "--window-size=1680,1050",
  "--user-data-dir=" + PROFILE_DIR,
  "about:blank",
]);

edge.on("exit", (code) => console.log("edge exited:", code));
edge.stderr.on("data", (d) => process.stderr.write(String(d).slice(0, 300)));

async function getTargetWsUrl() {
  for (let i = 0; i < 60; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${PORT}/json/list`);
      const list = await res.json();
      const page = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      if (page) return page.webSocketDebuggerUrl;
      // no page target yet: ask the browser to open one
      await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: "PUT" }).catch(() => {});
    } catch {}
    await sleep(500);
  }
  throw new Error("no CDP target");
}

let msgId = 0;
const pending = new Map();
let ws;

function send(method, params = {}) {
  const id = ++msgId;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function evalJs(expression) {
  const r = await send("Runtime.evaluate", {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails).slice(0, 400));
  return r.result.value;
}

const AUDIT_JS = `
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  await sleep(2500); // let data load
  const out = { url: location.href, title: document.title };
  const de = document.documentElement;
  out.viewport = { w: de.clientWidth, h: de.clientHeight };
  out.bodyScroll = { w: document.body.scrollWidth, cw: de.clientWidth };
  // horizontal overflow anywhere
  const overflow = [];
  document.querySelectorAll('*').forEach((el) => {
    if (el.scrollWidth > el.clientWidth + 2 && el.clientWidth > 0) {
      const cs = getComputedStyle(el);
      if (cs.overflowX === 'visible' || cs.overflowX === 'clip') {
        overflow.push({ cls: (el.className||'').toString().slice(0,80), tag: el.tagName, sw: el.scrollWidth, cw: el.clientWidth });
      }
    }
  });
  out.overflow = overflow.slice(0, 25);
  // font sizes in use
  const fonts = {};
  const tiny = [];
  document.querySelectorAll('body *').forEach((el) => {
    if (!el.textContent || !el.textContent.trim()) return;
    if (el.children.length > 0) return; // leaf-ish
    const cs = getComputedStyle(el);
    const fs = parseFloat(cs.fontSize);
    if (!fs) return;
    fonts[cs.fontSize] = (fonts[cs.fontSize] || 0) + 1;
    if (fs < 11) tiny.push({ cls: (el.className||'').toString().slice(0,60), fs: cs.fontSize, text: el.textContent.trim().slice(0,30) });
  });
  out.fontSizes = fonts;
  out.tinyFonts = tiny.slice(0, 20);
  // border radius inventory on visible boxes
  const radii = {};
  document.querySelectorAll('body *').forEach((el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) return;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') return;
    const key = cs.borderRadius;
    if (key && key !== '0px') radii[key] = (radii[key] || 0) + 1;
  });
  out.radii = radii;
  // headings & page structure
  out.headings = [...document.querySelectorAll('h1,h2,h3')].map((h) => ({
    tag: h.tagName, cls: (h.className||'').toString().slice(0,50), text: h.textContent.trim().slice(0,40),
    fs: getComputedStyle(h).fontSize, fw: getComputedStyle(h).fontWeight,
  })).slice(0, 30);
  // key component samples: buttons, inputs, tables, cards
  const sample = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return { h: r.height, fs: cs.fontSize, radius: cs.borderRadius, border: cs.borderWidth + ' ' + cs.borderColor, bg: cs.backgroundColor, color: cs.color };
  };
  out.samples = {
    btn: sample('.adm-btn'), btnPrimary: sample('.adm-btn--primary'),
    input: sample('.adm-input'), table: sample('.adm-table'),
    page: sample('.adm-page'), card: sample('.evc-card'),
  };
  // text left showing errors
  out.errors = [...document.querySelectorAll('.evc-error,.ops-error,.evl-error,.admin-error')].map((e)=>e.textContent.trim().slice(0,120));
  // main region bounding boxes for 3-col layouts
  const gridInfo = [];
  ['.evs-ds3col','.ops-page','.evl-cards','.evs-folder-grid'].forEach((sel) => {
    const el = document.querySelector(sel);
    if (!el) return;
    const cs = getComputedStyle(el);
    gridInfo.push({ sel, cols: cs.gridTemplateColumns, gap: cs.gap, w: el.getBoundingClientRect().width });
  });
  out.grids = gridInfo;
  return out;
})()
`;

async function screenshot(name) {
  const r = await send("Page.captureScreenshot", { format: "png" });
  writeFileSync(`${OUT_DIR}/${name}.png`, Buffer.from(r.data, "base64"));
}

const wsUrl = await getTargetWsUrl();
ws = new WebSocket(wsUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
ws.onmessage = (event) => {
  const msg = JSON.parse(event.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    if (msg.error) reject(new Error(msg.error.message));
    else resolve(msg.result);
  }
};

await send("Page.enable");
await send("Runtime.enable");

const results = {};
for (const page of PAGES) {
  await send("Page.navigate", { url: page.url });
  await sleep(3500);
  try {
    results[page.name] = await evalJs(AUDIT_JS);
    await screenshot(page.name);
    console.log(`OK ${page.name}`);
  } catch (err) {
    results[page.name] = { error: String(err) };
    console.log(`FAIL ${page.name}: ${err}`);
  }
}
writeFileSync(`${OUT_DIR}/audit.json`, JSON.stringify(results, null, 2));
console.log("DONE -> " + OUT_DIR + "/audit.json");
edge.kill();
process.exit(0);
