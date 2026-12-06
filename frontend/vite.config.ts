import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

/** 本仓库前端没装 @types/node；只在配置里读一个环境变量，声明够用。 */
declare const process: { env: Record<string, string | undefined> };

export default defineConfig({
  plugins: [react()],
  // 并行跑多个分支/worktree 时，各自指一个独立的预构建目录；共用 node_modules/.vite 会互相覆盖，
  // 表现是页面白屏、antd 报 Invalid hook call（两份 React）。
  cacheDir: process.env.VITE_CACHE_DIR || "node_modules/.vite",
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": {
        // 默认打本机 8000；并行跑别的分支时用 VITE_API_TARGET 指到另一个后端。
        target: process.env.VITE_API_TARGET || "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
