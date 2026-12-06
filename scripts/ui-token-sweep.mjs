// 一次性扫值：把页面 CSS 的字号、圆角、颜色收敛到 styles/tokens.css 的档位。
// 用法：node scripts/ui-token-sweep.mjs [--write]
import { readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../frontend/src/", import.meta.url));
const WRITE = process.argv.includes("--write");

const FONT = {
  7: 11, 8: 11, 8.5: 11, 9: 11, 9.5: 11, 10: 11, 10.5: 11, 11: 11,
  11.5: 12, 12: 12,
  12.5: 13, 13: 13, 13.5: 13,
  14: 14,
  14.5: 15, 15: 15, 15.5: 15,
  16: 17, 16.5: 17, 17: 17,
  18: 20, 20: 20, 21: 20, 22: 20,
  24: 28, 26: 28, 28: 28, 30: 28,
};

const RADIUS = {
  1: 1, 2: 2,
  3: 8, 4: 8, 5: 8, 6: 8, 7: 8, 8: 8, 9: 8,
  10: 12, 11: 12, 12: 12, 13: 12, 14: 12,
  15: 16, 16: 16, 17: 16, 18: 16, 20: 16, 24: 16,
};

const HEX = {
  "#2563eb": "var(--c-accent)", "#1d4ed8": "var(--c-accent-deep)",
  "#2456d6": "var(--c-accent)", "#175cd3": "var(--c-accent)",
  "#3b6ea8": "var(--c-accent)", "#4a7cb8": "var(--c-accent)",
  "#2f5c8f": "var(--c-accent)", "#4a7fa8": "var(--c-accent)",
  "#356a94": "var(--c-accent-deep)",
  "#eff4ff": "var(--c-accent-soft)", "#e8effc": "var(--c-accent-soft)",
  "#e4edf7": "var(--c-accent-soft)", "#eef4f9": "var(--c-accent-soft)",
  "#e8efff": "var(--c-accent-soft)", "#dbeafe": "var(--c-accent-soft)",
  "#e8f1fd": "var(--c-accent-soft)", "#d9e6f1": "var(--c-accent-tint)",

  "#101828": "var(--c-ink)", "#111827": "var(--c-ink)", "#1b1f24": "var(--c-ink)",
  "#1f2933": "var(--c-ink)", "#1e2a33": "var(--c-ink)", "#0f172a": "var(--c-ink)",
  "#344054": "var(--c-ink-2)", "#3d444d": "var(--c-ink-2)", "#475467": "var(--c-ink-2)",
  "#4a5560": "var(--c-ink-2)", "#4b5563": "var(--c-ink-2)", "#56626c": "var(--c-ink-2)",
  "#374151": "var(--c-ink-2)", "#3f4a54": "var(--c-ink-2)",
  "#667085": "var(--c-ink-3)", "#6a737d": "var(--c-ink-3)", "#656e77": "var(--c-ink-3)",
  "#6b7280": "var(--c-ink-3)", "#8b949c": "var(--c-ink-3)", "#98a2b3": "var(--c-ink-3)",
  "#8a939c": "var(--c-ink-3)", "#9aa4ae": "var(--c-ink-3)",
  "#b3bbc1": "var(--c-ink-4)", "#a6aeb5": "var(--c-ink-4)",

  "#e4e7ec": "var(--c-line)", "#e5e7eb": "var(--c-line)", "#e2e5e9": "var(--c-line)",
  "#d0d5dd": "var(--c-line-strong)", "#d9dbe0": "var(--c-line)",
  "#e6e8ec": "var(--c-line)", "#dfe3e8": "var(--c-line)",
  "#eff1f4": "var(--c-line-soft)", "#eef0f3": "var(--c-line-soft)",
  "#edf1f7": "var(--c-line-soft)", "#eceef2": "var(--c-line-soft)",
  "#f1f3f6": "var(--c-line-soft)", "#f2f4f7": "var(--c-line-soft)",
  "#e9ecf1": "var(--c-line-soft)", "#efece6": "var(--c-line-soft)",

  "#fafbfc": "var(--c-surface-2)", "#fbfcfd": "var(--c-surface-2)",
  "#f9fafb": "var(--c-surface-2)", "#fbfbfa": "var(--c-surface-2)",
  "#f7f8fa": "var(--c-canvas-sunken)", "#f6f7f9": "var(--c-canvas-sunken)",
  "#f5f6f8": "var(--c-canvas-sunken)", "#f4f5f7": "var(--c-canvas-sunken)",
  "#f5f4f1": "var(--c-canvas)", "#ecebe7": "var(--c-canvas-sunken)",
  "#f0f2f5": "var(--c-surface-3)", "#fffefb": "var(--c-surface)",

  "#b42318": "var(--c-danger)", "#d92d20": "var(--c-danger)", "#a34a45": "var(--c-danger)",
  "#b0524a": "var(--c-danger)", "#b4544a": "var(--c-danger)", "#c0362c": "var(--c-danger)",
  "#fef3f2": "var(--c-danger-soft)", "#faecec": "var(--c-danger-soft)",
  "#fbf0ee": "var(--c-danger-soft)", "#fdecea": "var(--c-danger-soft)",
  "#fecdca": "var(--c-danger-line)", "#f3c1bc": "var(--c-danger-line)",
  "#eccfcb": "var(--c-danger-line)", "#f5c2bd": "var(--c-danger-line)",
  "#027a48": "var(--c-success)", "#067647": "var(--c-success)", "#157347": "var(--c-success)",
  "#2f6b4a": "var(--c-success)", "#12805c": "var(--c-success)",
  "#ecfdf3": "var(--c-success-soft)", "#e9f3ed": "var(--c-success-soft)",
  "#e7f4ec": "var(--c-success-soft)",
  "#b54708": "var(--c-warn)", "#c2410c": "var(--c-warn)", "#97621f": "var(--c-warn)",
  "#9a5b00": "var(--c-warn)",
  "#fffaeb": "var(--c-warn-soft)", "#fbf1e6": "var(--c-warn-soft)",
  "#fff4e0": "var(--c-warn-soft)", "#fef3e6": "var(--c-warn-soft)",
  "#fedf89": "var(--c-warn-line)", "#f5d7a3": "var(--c-warn-line)",
};

const RGB = [
  [/rgba?\(\s*37\s*,\s*99\s*,\s*235\s*,/gi, "rgba(47, 92, 143,"],
  [/rgba?\(\s*59\s*,\s*110\s*,\s*168\s*,/gi, "rgba(47, 92, 143,"],
  [/rgba?\(\s*36\s*,\s*86\s*,\s*214\s*,/gi, "rgba(47, 92, 143,"],
  [/rgba?\(\s*30\s*,\s*42\s*,\s*51\s*,/gi, "rgba(31, 41, 51,"],
  [/rgba?\(\s*41\s*,\s*61\s*,\s*91\s*,/gi, "rgba(31, 41, 51,"],
  [/rgba?\(\s*16\s*,\s*24\s*,\s*40\s*,/gi, "rgba(31, 41, 51,"],
];

const files = [];
(function walk(dir) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    const s = statSync(p);
    if (s.isDirectory()) walk(p);
    else if (name.endsWith(".css") && !p.endsWith("tokens.css")) files.push(p);
  }
})(ROOT);

let totalFont = 0;
let totalRadius = 0;
let totalColor = 0;
const fontCount = {};
const radiusCount = {};

for (const file of files) {
  let src = readFileSync(file, "utf8");
  const before = src;

  src = src.replace(/font-size:\s*([0-9.]+)px/g, (m, raw) => {
    const n = Number(raw);
    if (!(n in FONT)) return m;
    const next = FONT[n];
    totalFont += 1;
    fontCount[`${raw}→${next}`] = (fontCount[`${raw}→${next}`] || 0) + 1;
    return `font-size: ${next}px`;
  });

  src = src.replace(/border-radius:\s*([^;{}]+);/g, (m, raw) => {
    if (raw.includes("var(")) return m;
    const mapped = raw.replace(/([0-9.]+)px/g, (pm, num) => {
      const n = Number(num);
      if (!(n in RADIUS)) return pm;
      totalRadius += 1;
      radiusCount[`${num}→${RADIUS[n]}`] = (radiusCount[`${num}→${RADIUS[n]}`] || 0) + 1;
      return `${RADIUS[n]}px`;
    });
    return `border-radius: ${mapped};`;
  });

  src = src.replace(/#[0-9a-fA-F]{3,8}\b/g, (hex) => {
    const key = hex.toLowerCase();
    if (!(key in HEX)) return hex;
    totalColor += 1;
    return HEX[key];
  });

  for (const [re, to] of RGB) {
    src = src.replace(re, to);
  }

  if (src !== before && WRITE) writeFileSync(file, src);
}

console.log(`字号 ${totalFont} 处`, fontCount);
console.log(`圆角 ${totalRadius} 处`, radiusCount);
console.log(`颜色 ${totalColor} 处`);
console.log(WRITE ? "已写入" : "dry-run，加 --write 才会落盘");
