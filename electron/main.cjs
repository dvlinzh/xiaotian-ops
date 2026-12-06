/* 本地宝小天客服 Ops · Electron 主进程
 *
 * 设计约束：
 * - 不使用系统默认标题栏；窗口按钮由 React 标题栏通过 preload 接管。
 * - 生产环境用 app:// 协议提供前端静态文件，并把 /api 反向代理到本机 Python 后端。
 * - 后端跟 Electron 一起启动，退出时一并回收；开发模式可复用已经在跑的 8000。
 */
const { app, BrowserWindow, Menu, dialog, ipcMain, net, protocol, shell } = require("electron");
const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const APP_NAME = "本地宝小天客服 Ops";
const APP_ID = "com.localbao.xiaotian.ops";
const ROOT = app.isPackaged ? process.resourcesPath : path.join(__dirname, "..");
const DIST = path.join(__dirname, "..", "frontend", "dist");
const BACKEND_DIR = app.isPackaged ? path.join(ROOT, "backend") : path.join(ROOT, "backend");
const IS_DEV = Boolean(process.env.ELECTRON_START_URL);

let mainWindow = null;
let backendProcess = null;
let backendPort = 8000;
let quitting = false;

protocol.registerSchemesAsPrivileged([
  {
    scheme: "app",
    privileges: {
      standard: true,
      secure: true,
      supportFetchAPI: true,
      corsEnabled: true,
      stream: true,
    },
  },
]);

app.setName(APP_NAME);
if (process.platform === "win32") app.setAppUserModelId(APP_ID);

function logPath() {
  const dir = path.join(app.getPath("userData"), "logs");
  fs.mkdirSync(dir, { recursive: true });
  return path.join(dir, "backend.log");
}

function pythonCommand() {
  const candidates = [
    process.env.TTZM_PYTHON,
    app.isPackaged && process.platform === "win32" ? path.join(ROOT, "python", "python.exe") : null,
    path.join(ROOT, ".venv", "Scripts", "python.exe"),
    path.join(ROOT, "backend", ".venv", "Scripts", "python.exe"),
    path.join(ROOT, ".venv", "bin", "python"),
    path.join(ROOT, "backend", ".venv", "bin", "python"),
  ].filter(Boolean);

  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) return candidate;
  }

  const probe = process.platform === "win32"
    ? spawnSync("where.exe", ["python.exe"], { encoding: "utf8" })
    : spawnSync("which", ["python3"], { encoding: "utf8" });
  if (probe.status === 0) {
    const first = String(probe.stdout || "").split(/\r?\n/).map((line) => line.trim()).find(Boolean);
    if (first) return first;
  }
  return process.platform === "win32" ? "python.exe" : "python3";
}

function requestHealth(port, timeout = 1200) {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/api/health", timeout }, (res) => {
      let body = "";
      res.setEncoding("utf8");
      res.on("data", (chunk) => { body += chunk; });
      res.on("end", () => {
        try {
          resolve({ ok: res.statusCode === 200, data: JSON.parse(body) });
        } catch {
          resolve({ ok: res.statusCode === 200, data: null });
        }
      });
    });
    req.on("timeout", () => { req.destroy(); resolve({ ok: false, data: null }); });
    req.on("error", () => resolve({ ok: false, data: null }));
  });
}

async function waitForBackend(port, timeoutMs = 90000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const health = await requestHealth(port);
    if (health.ok) return true;
    await new Promise((resolve) => setTimeout(resolve, 450));
  }
  return false;
}

function isOurBackend(health) {
  const name = String(health?.data?.app || "");
  return name.includes("本地宝小天客服 Ops");
}

function databaseUrlForPackagedApp() {
  const dataDir = path.join(app.getPath("userData"), "data");
  fs.mkdirSync(dataDir, { recursive: true });
  return `sqlite:///${path.join(dataDir, "app.db").replace(/\\/g, "/")}`;
}

async function startBackend() {
  // 开发模式固定 8000，Vite 的代理也指这里；生产模式遇到占用会换端口。
  const preferred = Number(process.env.TTZM_BACKEND_PORT || 8000);
  const existing = await requestHealth(preferred);
  if (existing.ok && isOurBackend(existing)) {
    backendPort = preferred;
    console.log(`[backend] 复用已运行的后端 :${backendPort}`);
    return true;
  }
  if (existing.ok && IS_DEV) {
    throw new Error(`端口 ${preferred} 已被其他服务占用，请先关闭它再启动开发模式。`);
  }

  backendPort = preferred;
  if (existing.ok && !IS_DEV) {
    backendPort = 8765;
    while (backendPort < 8800 && (await requestHealth(backendPort)).ok) backendPort += 1;
  }

  const python = pythonCommand();
  const env = {
    ...process.env,
    PYTHONUNBUFFERED: "1",
    PYTHONPATH: BACKEND_DIR,
    CORS_ORIGINS: "http://localhost:5173,http://127.0.0.1:5173,app://bundle",
    KNOWLEDGE_DIR: path.join(ROOT, "knowledge"),
  };
  if (app.isPackaged) {
    env.DATABASE_URL = env.DATABASE_URL || databaseUrlForPackagedApp();
    env.EVIDENCE_DIR = path.join(app.getPath("userData"), "data", "evidence");
  }

  const logFile = logPath();
  const logFd = fs.openSync(logFile, "a");
  const args = ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(backendPort)];
  backendProcess = spawn(python, args, {
    cwd: BACKEND_DIR,
    env,
    windowsHide: true,
    stdio: ["ignore", logFd, logFd],
  });
  backendProcess.on("exit", (code) => {
    fs.writeSync(logFd, `\n[electron] backend exited ${code}\n`);
  });
  backendProcess.on("error", (error) => {
    try { fs.writeSync(logFd, `\n[electron] backend spawn error: ${error.message}\n`); } catch {}
  });

  const ok = await waitForBackend(backendPort);
  if (!ok) {
    throw new Error(`后端未能在 90 秒内启动。日志：${logFile}`);
  }
  console.log(`[backend] 已启动 :${backendPort} (${python})`);
  return true;
}

function stopBackend() {
  if (!backendProcess || backendProcess.killed) return;
  const pid = backendProcess.pid;
  try {
    if (process.platform === "win32") {
      spawnSync("taskkill", ["/pid", String(pid), "/T", "/F"], { windowsHide: true });
    } else {
      backendProcess.kill("SIGTERM");
    }
  } catch {
    try { backendProcess.kill(); } catch {}
  }
  backendProcess = null;
}

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
  ".ttf": "font/ttf",
  ".map": "application/json; charset=utf-8",
};

function staticResponse(filePath) {
  const ext = path.extname(filePath).toLowerCase();
  const body = fs.readFileSync(filePath);
  return new Response(body, {
    status: 200,
    headers: {
      "content-type": MIME[ext] || "application/octet-stream",
      "cache-control": ext === ".html" ? "no-store" : "public, max-age=31536000, immutable",
    },
  });
}

async function serveStatic(url) {
  let pathname;
  try {
    pathname = decodeURIComponent(url.pathname);
  } catch {
    pathname = "/";
  }
  const relative = pathname === "/" ? "index.html" : pathname.replace(/^[/\\]+/, "");
  const candidate = path.resolve(DIST, relative);
  if (!candidate.startsWith(path.resolve(DIST))) {
    return new Response("Forbidden", { status: 403 });
  }
  let filePath = candidate;
  if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
    filePath = path.join(DIST, "index.html");
  }
  if (!fs.existsSync(filePath)) {
    return new Response("前端尚未构建：请先运行 npm run build:web", { status: 503 });
  }
  return staticResponse(filePath);
}

async function proxyApi(request, url) {
  const target = `http://127.0.0.1:${backendPort}${url.pathname}${url.search}`;
  const headers = {};
  for (const [key, value] of request.headers.entries()) {
    if (["host", "origin", "referer", "content-length"].includes(key.toLowerCase())) continue;
    headers[key] = value;
  }
  const init = { method: request.method, headers, redirect: "manual" };
  if (!["GET", "HEAD"].includes(request.method)) {
    init.body = Buffer.from(await request.arrayBuffer());
  }
  const response = await net.fetch(target, init);
  const responseHeaders = new Headers(response.headers);
  responseHeaders.delete("content-encoding");
  responseHeaders.delete("content-length");
  responseHeaders.delete("transfer-encoding");
  return new Response(response.body, { status: response.status, headers: responseHeaders });
}

function registerAppProtocol() {
  protocol.handle("app", async (request) => {
    try {
      const url = new URL(request.url);
      if (url.pathname === "/api" || url.pathname.startsWith("/api/")) {
        return await proxyApi(request, url);
      }
      return await serveStatic(url);
    } catch (error) {
      console.error("[app://]", error);
      return new Response(`应用资源加载失败：${error.message}`, {
        status: 500,
        headers: { "content-type": "text/plain; charset=utf-8" },
      });
    }
  });
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1500,
    height: 940,
    minWidth: 1120,
    minHeight: 700,
    frame: false,
    show: false,
    backgroundColor: "#eef2f8",
    roundedCorners: true,
    autoHideMenuBar: true,
    title: APP_NAME,
    icon: path.join(__dirname, "..", "build", "icon.png"),
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      spellcheck: false,
    },
  });

  mainWindow.once("ready-to-show", () => mainWindow.show());
  mainWindow.on("maximize", () => mainWindow.webContents.send("window:maximized", true));
  mainWindow.on("unmaximize", () => mainWindow.webContents.send("window:maximized", false));
  mainWindow.on("closed", () => { mainWindow = null; });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });

  mainWindow.webContents.on("before-input-event", (event, input) => {
    if (input.type !== "keyDown") return;
    const ctrl = input.control || input.meta;
    if (input.key === "F12" || (ctrl && input.shift && input.key.toLowerCase() === "i")) {
      mainWindow.webContents.toggleDevTools();
      event.preventDefault();
    }
    if (ctrl && input.key.toLowerCase() === "r") {
      mainWindow.webContents.reload();
      event.preventDefault();
    }
  });

  if (IS_DEV) {
    mainWindow.loadURL(process.env.ELECTRON_START_URL);
  } else {
    mainWindow.loadURL("app://bundle/");
  }
}

function installWindowIpc() {
  const windowOf = (event) => BrowserWindow.fromWebContents(event.sender);
  ipcMain.handle("window:minimize", (event) => windowOf(event)?.minimize());
  ipcMain.handle("window:toggle-maximize", (event) => {
    const win = windowOf(event);
    if (!win) return false;
    if (win.isMaximized()) win.unmaximize();
    else win.maximize();
    return win.isMaximized();
  });
  ipcMain.handle("window:close", (event) => windowOf(event)?.close());
  ipcMain.handle("window:is-maximized", (event) => Boolean(windowOf(event)?.isMaximized()));
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  });

  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    registerAppProtocol();
    installWindowIpc();
    try {
      await startBackend();
    } catch (error) {
      dialog.showErrorBox("本地宝小天客服 Ops 启动失败", `${error.message}\n\n请检查本机 Python 环境和后端日志。`);
      app.quit();
      return;
    }
    createWindow();
    app.on("activate", () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow();
    });
  });

  app.on("window-all-closed", () => {
    if (process.platform !== "darwin") app.quit();
  });

  app.on("before-quit", () => {
    if (quitting) return;
    quitting = true;
    stopBackend();
  });
}
