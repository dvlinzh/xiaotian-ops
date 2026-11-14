// Interaction verification: renders pages, clicks into detail views, checks
// the improved components exist and carry the expected styles.
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";

const EDGE = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const PORT = 9224;

const edge = spawn(EDGE, [
  "--headless",
  "--disable-gpu",
  "--hide-scrollbars",
  `--remote-debugging-port=${PORT}`,
  "--window-size=1680,1050",
  "--user-data-dir=" + (process.env.TEMP || "/tmp") + "/edge-ui-verify-profile",
  "about:blank",
]);

async function getTargetWsUrl() {
  for (let i = 0; i < 60; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${PORT}/json/list`);
      const list = await res.json();
      const page = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      if (page) return page.webSocketDebuggerUrl;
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
  const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails).slice(0, 300));
  return r.result.value;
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
await send("Runtime.enable");

const results = {};

// ---- evalset detail view ----
await send("Page.navigate", { url: "http://127.0.0.1:5173/admin/evalset" }).catch(()=>{});
await send("Page.enable");
await sleep(3500);
results.evalset = await evalJs(`(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const folder = document.querySelector('.evs-folder:not(.evs-folder--new)');
  if (!folder) return { error: 'no folder card' };
  folder.click();
  await sleep(1200);
  const dsbar = document.querySelector('.evs-dsbar');
  const railItem = document.querySelector('.evs-rail__item');
  const placeholder = document.querySelector('.evs-placeholder');
  const crumbs = document.querySelector('.evs-crumbs');
  const style = (el) => {
    if (!el) return null;
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return { bg: cs.backgroundColor, border: cs.borderTopWidth + ' ' + cs.borderTopColor, radius: cs.borderRadius, pad: cs.padding, h: Math.round(r.height) };
  };
  return {
    dsbar: style(dsbar),
    dsbarHasName: dsbar ? dsbar.querySelector('.evs-dsbar__name') !== null : null,
    railItem: style(railItem),
    placeholder: placeholder ? placeholder.textContent.trim().slice(0, 40) : null,
    crumbsText: crumbs ? crumbs.textContent.trim().replace(/\\s+/g, ' ') : null,
    h1: document.querySelector('.adm-page-title')?.textContent.trim(),
    activeItem: document.querySelector('.evs-rail__item.is-active') ? getComputedStyle(document.querySelector('.evs-rail__item.is-active')).backgroundColor : null,
  };
})()`);

// ---- eval (Studio) ----
await send("Page.navigate", { url: "http://127.0.0.1:5173/admin/eval" });
await sleep(3500);
results.eval = await evalJs(`(() => {
  const configGrid = document.querySelector('.evx-config');
  const toggle = document.querySelector('.evx-blocktoggle');
  const statusCells = [...document.querySelectorAll('.evx-statuscell')].slice(0, 3).map((c) => c.textContent.trim().slice(0, 30));
  const histBar = document.querySelector('.evs-runs__bar');
  const histTop = histBar ? Math.round(histBar.getBoundingClientRect().top) : null;
  return {
    configCollapsed: configGrid === null,
    toggleText: toggle ? toggle.textContent.trim().replace(/\\s+/g, ' ').slice(0, 40) : null,
    statusCells,
    histTop,
  };
})()`);

// ---- evaluators card meta wrap ----
await send("Page.navigate", { url: "http://127.0.0.1:5173/admin/evaluators" });
await sleep(3500);
results.evaluators = await evalJs(`(() => {
  const card = document.querySelector('.evl-card:not(.evl-card--new)');
  if (!card) return { error: 'no card' };
  const cs = getComputedStyle(card.querySelector('.evl-card__meta'));
  const desc = card.querySelector('.evl-card__desc');
  return {
    metaWhite: cs.whiteSpace,
    metaClamp: cs.webkitLineClamp,
    desc: desc ? desc.textContent.trim().slice(0, 40) : null,
    kindGone: card.querySelector('.evl-card__kind') === null,
    titleFs: getComputedStyle(document.querySelector('.evl-group__title')).fontSize,
  };
})()`);

// ---- ops bottom bars ----
await send("Page.navigate", { url: "http://127.0.0.1:5173/admin/ops" });
await sleep(3500);
results.ops = await evalJs(`(() => {
  const foot = document.querySelector('.ops-main__foot');
  const decide = document.querySelector('.ops-decide');
  const tag = document.querySelector('.ops-tag');
  return {
    footBg: foot ? getComputedStyle(foot).backgroundColor : null,
    footBorder: foot ? getComputedStyle(foot).borderTopWidth : null,
    decideBg: decide ? getComputedStyle(decide).backgroundColor : null,
    tagFs: tag ? getComputedStyle(tag).fontSize : null,
    shortcutFs: document.querySelector('.ops-shortcut') ? getComputedStyle(document.querySelector('.ops-shortcut')).fontSize : null,
  };
})()`);

console.log(JSON.stringify(results, null, 2));
edge.kill();
process.exit(0);
