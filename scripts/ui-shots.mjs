// 截图：用 headless Edge + CDP 逐页截取主要界面，供视觉评审比稿。
// 用法：node scripts/ui-shots.mjs [outDir]
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { writeFileSync, mkdirSync } from "node:fs";

const EDGE = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const PORT = 9224;
const OUT_DIR = process.argv[2] || "ui-audit-out/shots";
mkdirSync(OUT_DIR, { recursive: true });
const PROFILE_DIR = `${process.env.TEMP || OUT_DIR}/edge-ui-shots-profile`;

const PAGES = [
  { name: "login", url: "http://127.0.0.1:5173/login" },
  { name: "admin-overview", url: "http://127.0.0.1:5173/admin/overview" },
  { name: "admin-customer", url: "http://127.0.0.1:5173/admin/customer" },
  { name: "admin-workbench", url: "http://127.0.0.1:5173/admin/workbench" },
  { name: "admin-tickets", url: "http://127.0.0.1:5173/admin/tickets" },
  { name: "admin-sessions", url: "http://127.0.0.1:5173/admin/sessions" },
  { name: "admin-evalset", url: "http://127.0.0.1:5173/admin/evalset" },
  { name: "admin-eval", url: "http://127.0.0.1:5173/admin/eval" },
  { name: "admin-evaluators", url: "http://127.0.0.1:5173/admin/evaluators" },
  { name: "admin-observe", url: "http://127.0.0.1:5173/admin/observe" },
  { name: "admin-review", url: "http://127.0.0.1:5173/admin/review" },
  { name: "admin-signal-rules", url: "http://127.0.0.1:5173/admin/config/signal-rules" },
  { name: "admin-config-llm", url: "http://127.0.0.1:5173/admin/config/llm/safety" },
  { name: "admin-config-snapshots", url: "http://127.0.0.1:5173/admin/config/llm/snapshots" },
  { name: "admin-config-resources", url: "http://127.0.0.1:5173/admin/config/resources/tools" },
  { name: "admin-orders", url: "http://127.0.0.1:5173/admin/orders" },
  { name: "admin-permissions", url: "http://127.0.0.1:5173/admin/permissions" },
  { name: "admin-audit", url: "http://127.0.0.1:5173/admin/audit" },
];

const edge = spawn(EDGE, [
  "--headless=new",
  "--disable-gpu",
  "--hide-scrollbars",
  `--remote-debugging-port=${PORT}`,
  "--window-size=1600,1000",
  "--user-data-dir=" + PROFILE_DIR,
  "about:blank",
]);
edge.stderr.on("data", (d) => process.stderr.write(String(d).slice(0, 200)));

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

const wsUrl = await getTargetWsUrl();
ws = new WebSocket(wsUrl);
await new Promise((resolve, reject) => {
  ws.onopen = resolve;
  ws.onerror = reject;
});
ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
  }
};

await send("Page.enable");
await send("Runtime.enable");
await send("Emulation.setDeviceMetricsOverride", {
  width: 1600,
  height: 1000,
  deviceScaleFactor: 1,
  mobile: false,
});

for (const page of PAGES) {
  await send("Page.navigate", { url: page.url });
  await sleep(3200);
  const shot = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  writeFileSync(`${OUT_DIR}/${page.name}.png`, Buffer.from(shot.data, "base64"));
  console.log("shot:", page.name);
}

ws.close();
edge.kill();
