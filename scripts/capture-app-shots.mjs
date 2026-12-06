// 用 Electron 的 remote debugging 端口截取应用真实界面。
// 用法：node scripts/capture-app-shots.mjs [cdpPort] [apiPort]
import { mkdirSync, writeFileSync } from "node:fs";
import { setTimeout as sleep } from "node:timers/promises";

const CDP_PORT = Number(process.argv[2] || 9225);
const API_PORT = Number(process.argv[3] || 8765);
const OUT_DIR = "docs/screenshots";
mkdirSync(OUT_DIR, { recursive: true });

const PAGES = [
  { name: "01-login", path: "/login", auth: false, wait: 1800 },
  { name: "02-dashboard", path: "/admin/dashboard", wait: 3600 },
  { name: "03-workbench", path: "/admin/workbench", wait: 4200 },
  { name: "04-customer", path: "/admin/customer", wait: 3200 },
  { name: "05-orders", path: "/admin/orders", wait: 3200 },
  { name: "06-sessions", path: "/admin/observe", wait: 4200 },
  { name: "07-evalset", path: "/admin/developer/evalset", wait: 9000 },
  { name: "08-diagnosis", path: "/admin/diagnosis", wait: 3600 },
  { name: "09-knowledge", path: "/admin/knowledge-admin", wait: 3600 },
  { name: "10-model", path: "/admin/developer/model", wait: 3600 },
  { name: "11-shift", path: "/admin/shift-schedule", wait: 3600 },
  { name: "12-permissions", path: "/admin/permissions", wait: 3200 },
];

async function login() {
  const response = await fetch(`http://127.0.0.1:${API_PORT}/api/auth/login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ employee_no: "1000000", password: "1123456" }),
  });
  if (!response.ok) throw new Error(`登录失败 HTTP ${response.status}: ${await response.text()}`);
  return response.json();
}

async function findPage() {
  for (let i = 0; i < 60; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${CDP_PORT}/json/list`);
      const list = await res.json();
      const page = list.find((item) => item.type === "page" && String(item.url).startsWith("app://"));
      if (page) return page;
    } catch {}
    await sleep(500);
  }
  throw new Error("没有找到 Electron 页面，请确认 --remote-debugging-port 已开启");
}

let id = 0;
const pending = new Map();
let ws;

function send(method, params = {}) {
  const next = ++id;
  return new Promise((resolve, reject) => {
    pending.set(next, { resolve, reject });
    ws.send(JSON.stringify({ id: next, method, params }));
  });
}

async function evaluate(expression) {
  const result = await send("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.text || "页面脚本执行失败");
  }
  return result.result?.value;
}

async function navigate(path) {
  await send("Page.navigate", { url: `app://bundle${path}` });
  await sleep(500);
}

const page = await findPage();
ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  ws.onopen = resolve;
  ws.onerror = reject;
});
ws.onmessage = (event) => {
  const message = JSON.parse(event.data);
  if (!message.id || !pending.has(message.id)) return;
  const { resolve, reject } = pending.get(message.id);
  pending.delete(message.id);
  message.error ? reject(new Error(JSON.stringify(message.error))) : resolve(message.result);
};

await send("Page.enable");
await send("Runtime.enable");
await send("Emulation.setDeviceMetricsOverride", {
  width: 1500,
  height: 940,
  deviceScaleFactor: 1,
  mobile: false,
});

await navigate("/login");
await evaluate("localStorage.clear()");
await sleep(1200);

for (const item of PAGES) {
  if (process.env.ONLY && !item.name.includes(process.env.ONLY)) continue;
  if (item.auth !== false) {
    const auth = await login();
    await evaluate(`
      localStorage.setItem("ttzm_token", ${JSON.stringify(auth.access_token)});
      localStorage.setItem("ttzm_user", ${JSON.stringify(JSON.stringify(auth.user))});
    `);
  } else {
    await evaluate("localStorage.clear()");
  }
  await navigate(item.path);
  await sleep(item.wait || 3000);
  const shot = await send("Page.captureScreenshot", {
    format: "png",
    fromSurface: true,
    captureBeyondViewport: false,
  });
  writeFileSync(`${OUT_DIR}/${item.name}.png`, Buffer.from(shot.data, "base64"));
  console.log("shot:", item.name);
}

ws.close();
