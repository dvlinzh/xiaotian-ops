// Capture console errors and page state for a URL.
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";

const EDGE = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const PORT = 9226;
const url = process.argv[2] || "http://127.0.0.1:5173/";
const PROFILE = `${process.env.TEMP}/edge-cdp-console`;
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
    return;
  }
  if (m.method === "Runtime.exceptionThrown") {
    const d = m.params.exceptionDetails;
    console.log("EXCEPTION:", d.text, d.exception?.description || "", d.url || "", d.lineNumber, d.columnNumber);
  }
  if (m.method === "Log.entryAdded") {
    const e = m.params.entry;
    console.log("LOG:", e.level, e.text, e.url || "");
  }
  if (m.method === "Runtime.consoleAPICalled" && ["error", "warning"].includes(m.params.type)) {
    console.log("CONSOLE:", m.params.type, m.params.args.map((a) => a.value ?? a.description).join(" "));
  }
  if (m.method === "Network.loadingFailed") {
    console.log("NETFAIL:", m.params.errorText, m.params.blockedReason || "", m.params.type);
  }
};
const send = (method, params = {}) =>
  new Promise((res, rej) => { const i = ++id; pending.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params })); });

await send("Runtime.enable");
await send("Log.enable");
await send("Network.enable");
await send("Page.enable");
await send("Page.navigate", { url });
await sleep(5000);
const r = await send("Runtime.evaluate", {
  expression: `JSON.stringify({title:document.title,url:location.href,root:document.getElementById('root')?.innerHTML?.slice(0,500)||'',body:document.body.innerText.slice(0,800),scripts:[...document.scripts].map(s=>s.src)})`,
  returnByValue: true,
});
console.log("PAGE:", r.result?.value);
ws.close();
edge.kill();
