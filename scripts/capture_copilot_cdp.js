/* 通过 Chrome DevTools Protocol 截 Copilot 配置页。
 * 仅本地生成 README 截图，不进入产品运行时。
 */
const fs = require("fs");
const path = require("path");

const BASE = process.env.CAPTURE_BASE || "http://127.0.0.1:5174";
const CDP = process.env.CDP_BASE || "http://127.0.0.1:9223";
const OUT_DIR = path.join(__dirname, "..", "docs", "screenshots");

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function createTarget(url) {
  const response = await fetch(`${CDP}/json/new?${encodeURIComponent(url)}`, { method: "PUT" });
  if (!response.ok) throw new Error(`create target failed: ${response.status}`);
  return response.json();
}

function connect(wsUrl) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(wsUrl);
    const pending = new Map();
    let nextId = 1;
    const listeners = new Map();
    ws.addEventListener("open", () => resolve({ ws, send, on }));
    ws.addEventListener("error", reject);
    ws.addEventListener("message", (event) => {
      const message = JSON.parse(event.data);
      if (message.id) {
        const entry = pending.get(message.id);
        if (!entry) return;
        pending.delete(message.id);
        if (message.error) entry.reject(new Error(JSON.stringify(message.error)));
        else entry.resolve(message.result);
        return;
      }
      const queue = listeners.get(message.method);
      if (queue) queue.forEach((fn) => fn(message.params));
      listeners.delete(message.method);
    });

    function send(method, params = {}) {
      const id = nextId++;
      return new Promise((resolve, reject) => {
        pending.set(id, { resolve, reject });
        ws.send(JSON.stringify({ id, method, params }));
      });
    }

    function on(method) {
      return new Promise((resolve) => {
        const queue = listeners.get(method) || [];
        queue.push(resolve);
        listeners.set(method, queue);
      });
    }
  });
}

async function capture(client, name) {
  const { data } = await client.send("Page.captureScreenshot", {
    format: "png",
    captureBeyondViewport: false,
    fromSurface: true,
  });
  const file = path.join(OUT_DIR, name);
  fs.writeFileSync(file, Buffer.from(data, "base64"));
  console.log("saved", file);
}

async function main() {
  const target = await createTarget(`${BASE}/login`);
  const client = await connect(target.webSocketDebuggerUrl);
  await client.send("Page.enable");
  await client.send("Runtime.enable");
  await client.send("Emulation.setDeviceMetricsOverride", {
    width: 1440,
    height: 900,
    deviceScaleFactor: 1,
    mobile: false,
  });

  const loaded = client.on("Page.loadEventFired");
  await client.send("Page.navigate", { url: `${BASE}/login` });
  await loaded;
  await sleep(900);

  const login = await client.send("Runtime.evaluate", {
    expression: `(async () => {
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ employee_no: '1000000', password: '1123456' }),
      });
      const text = await response.text();
      if (!response.ok) return { ok: false, status: response.status, text };
      const data = JSON.parse(text);
      localStorage.setItem('ttzm_token', data.access_token);
      localStorage.setItem('ttzm_user', JSON.stringify(data.user));
      return { ok: true, user: data.user.employee_no };
    })()`,
    awaitPromise: true,
    returnByValue: true,
  });
  console.log("login", JSON.stringify(login.result.value));
  if (!login.result.value?.ok) throw new Error("login failed");

  const pageLoaded = client.on("Page.loadEventFired");
  await client.send("Page.navigate", { url: `${BASE}/admin/developer/copilot` });
  await pageLoaded;
  await sleep(2600);
  await capture(client, "13-copilot-config.png");

  const clicked = await client.send("Runtime.evaluate", {
    expression: `(() => {
      const buttons = Array.from(document.querySelectorAll('button'));
      const target = buttons.find((button) => button.textContent.trim() === '生成中');
      if (target) target.click();
      return Boolean(target);
    })()`,
    returnByValue: true,
  });
  console.log("clicked-generating", clicked.result.value);
  await sleep(850);
  await capture(client, "14-copilot-generating.png");

  await client.send("Runtime.evaluate", {
    expression: `(() => {
      const buttons = Array.from(document.querySelectorAll('button'));
      const target = buttons.find((button) => button.textContent.trim() === '已完成');
      if (target) target.click();
      return Boolean(target);
    })()`,
    returnByValue: true,
  });
  await sleep(500);
  const opened = await client.send("Runtime.evaluate", {
    expression: `(() => {
      const buttons = Array.from(document.querySelectorAll('button'));
      const target = buttons.find((button) => button.textContent.trim() === '查看原文');
      if (target) target.click();
      return Boolean(target);
    })()`,
    returnByValue: true,
  });
  console.log("clicked-evidence", opened.result.value);
  await sleep(750);
  await capture(client, "15-copilot-evidence.png");

  client.ws.close();
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
