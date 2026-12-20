// Copia os assets de terceiros de node_modules/ para static/ (versionado no repositório).
// Assim, o deploy (imagem Docker) serve os ficheiros sem precisar de Node nem de CDNs externas.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const modules = join(root, "node_modules");
const staticDir = join(root, "static");

// Ícones Lucide usados nos templates (ver DESIGN_SYSTEM.md §7). Acrescentar aqui ao usar um novo.
const ICONS = [
  "arrow-left",
  "arrow-left-right",
  "bell",
  "building-2",
  "calendar",
  "chevron-down",
  "check",
  "circle-alert",
  "circle-check",
  "clock",
  "contact",
  "download",
  "history",
  "inbox",
  "info",
  "layout-dashboard",
  "list-todo",
  "log-out",
  "mail",
  "menu",
  "message-circle",
  "pencil",
  "plus",
  "search",
  "sliders-horizontal",
  "square-check",
  "tags",
  "target",
  "trash-2",
  "triangle-alert",
  "upload",
  "user-round",
  "users",
  "x",
];

const FONT_WEIGHTS = [400, 500, 600];

const files = [
  ["htmx.org/dist/htmx.min.js", "vendor/htmx.min.js"],
  ["alpinejs/dist/cdn.min.js", "vendor/alpine.min.js"],
  ...FONT_WEIGHTS.map((weight) => [
    `@fontsource/inter/files/inter-latin-${weight}-normal.woff2`,
    `vendor/fonts/inter-latin-${weight}-normal.woff2`,
  ]),
  ...ICONS.map((name) => [`lucide-static/icons/${name}.svg`, `icons/${name}.svg`]),
];

for (const [from, to] of files) {
  const target = join(staticDir, to);
  mkdirSync(dirname(target), { recursive: true });
  copyFileSync(join(modules, from), target);
}

console.log(`${files.length} ficheiros copiados para static/.`);
