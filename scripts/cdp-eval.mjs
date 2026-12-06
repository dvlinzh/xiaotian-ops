// 在指定页面执行一段 JS 并打印结果（用于核对样式与 DOM 尺寸）。
// 用法：node scripts/cdp-eval.mjs <url> <js-file> [waitMs]
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { readFileSync } from "node:fs";

const EDGE = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const PORT = 9225;
const [url, scriptPath, waitRaw, shotPath, clipRaw] = process.argv.slice(2);
const wait = Number(waitRaw || 3200);
const js = readFileSync(scriptPath, "utf8");
const PROFILE = `${process.env.TEMP}/edge-cdp-eval`;

const edge = spawn(EDGE, [
  "--headless=new", "--disable-gpu", "--hide-scrollbars",
  `--remote-debugging-port=${PORT}`, "--window-size=1600,1000",
  `--user-data-dir=${PROFILE}`, "about:blank",
]);
edge.stderr.on("data", () => {});

async function wsUrl() {
  for (let i = 0; i < 60; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const p = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      if (p) return p.webSocketDebuggerUrl;
      await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: "PUT" }).catch(() => {});
    } catch {}
    await sleep(500);
  }
  throw new Error("no target");
}

const ws = new WebSocket(await wsUrl());
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
let id = 0;
const pending = new Map();
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) {
    const { res, rej } = pending.get(m.id);
    pending.delete(m.id);
    m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result);
  }
};
const send = (method, params = {}) =>
  new Promise((res, rej) => { const i = ++id; pending.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params })); });

await send("Page.enable");
await send("Runtime.enable");
await send("Emulation.setDeviceMetricsOverride", {
  width: Number(process.env.SHOT_W || 1600),
  height: Number(process.env.SHOT_H || 1000),
  deviceScaleFactor: 1,
  mobile: false,
});
await send("Page.navigate", { url });
await sleep(wait);
const r = await send("Runtime.evaluate", { expression: js, returnByValue: true, awaitPromise: true });
console.log(JSON.stringify(r.result?.value ?? r, null, 2));
if (shotPath) {
  const params = { format: "png" };
  if (clipRaw) {
    const [x, y, width, height] = clipRaw.split(",").map(Number);
    params.clip = { x, y, width, height, scale: 2 };
  }
  const shot = await send("Page.captureScreenshot", params);
  const { writeFileSync } = await import("node:fs");
  writeFileSync(shotPath, Buffer.from(shot.data, "base64"));
}
ws.close();
edge.kill();
