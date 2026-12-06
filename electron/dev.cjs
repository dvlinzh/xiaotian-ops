/* 开发启动器：先挑后端端口、起 Vite，再起 Electron；任一方退出就一起收掉。
 * 不依赖 concurrently / wait-on。
 */
const { spawn, spawnSync } = require("node:child_process");
const http = require("node:http");
const path = require("node:path");

const ROOT = path.join(__dirname, "..");
const isWindows = process.platform === "win32";
const npm = isWindows ? "npm.cmd" : "npm";
const electronModule = require("electron");
const electronPath = typeof electronModule === "string" ? electronModule : electronModule.default;
let vite = null;
let electronApp = null;
let closing = false;

function health(port, timeout = 900) {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/api/health", timeout }, (res) => {
      let body = "";
      res.setEncoding("utf8");
      res.on("data", (chunk) => { body += chunk; });
      res.on("end", () => {
        try {
          resolve({ ok: res.statusCode === 200, app: JSON.parse(body).app || "" });
        } catch {
          resolve({ ok: res.statusCode === 200, app: "" });
        }
      });
    });
    req.on("timeout", () => { req.destroy(); resolve({ ok: false, app: "" }); });
    req.on("error", () => resolve({ ok: false, app: "" }));
  });
}

async function pickBackendPort() {
  for (const port of [8000, 8765, 8766, 8767, 8768]) {
    const result = await health(port);
    if (!result.ok) return port;
    if (String(result.app).includes("本地宝小天客服 Ops")) return port;
  }
  return 8769;
}

function waitForVite(timeoutMs = 45000) {
  const deadline = Date.now() + timeoutMs;
  return new Promise((resolve) => {
    const tick = () => {
      const req = http.get({ host: "127.0.0.1", port: 5173, path: "/", timeout: 1000 }, (res) => {
        res.resume();
        resolve(res.statusCode === 200);
      });
      req.on("timeout", () => { req.destroy(); retry(); });
      req.on("error", retry);
    };
    const retry = () => {
      if (Date.now() >= deadline) resolve(false);
      else setTimeout(tick, 350);
    };
    tick();
  });
}

function stop(child) {
  if (!child || child.killed) return;
  try {
    if (isWindows) spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { windowsHide: true });
    else child.kill("SIGTERM");
  } catch {}
}

function shutdown(code = 0) {
  if (closing) return;
  closing = true;
  stop(electronApp);
  stop(vite);
  process.exit(code);
}

(async () => {
  const backendPort = await pickBackendPort();
  console.log(`[dev] 后端端口：${backendPort}`);

  vite = spawn(npm, ["run", "dev", "--", "--host", "127.0.0.1", "--strictPort"], {
    cwd: path.join(ROOT, "frontend"),
    stdio: "inherit",
    windowsHide: true,
    env: { ...process.env, VITE_API_TARGET: `http://127.0.0.1:${backendPort}` },
  });
  vite.on("exit", (code) => { if (!closing) shutdown(code || 1); });

  const ready = await waitForVite();
  if (!ready) {
    console.error("[dev] Vite 未能在 45 秒内启动。");
    shutdown(1);
    return;
  }

  electronApp = spawn(electronPath, ["."], {
    cwd: ROOT,
    stdio: "inherit",
    windowsHide: false,
    env: {
      ...process.env,
      ELECTRON_START_URL: "http://127.0.0.1:5173",
      TTZM_BACKEND_PORT: String(backendPort),
    },
  });
  electronApp.on("exit", (code) => { if (!closing) shutdown(code || 0); });
})();

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));
