/** Builds the demo that needs no server: npx vite build --config demo/vite.config.ts (after build_data.py). */
import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import autoprefixer from "autoprefixer";
import tailwindcss from "tailwindcss";
import { defineConfig } from "vite";
import tailwind from "../tailwind.config.js";

const here = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  root: here,
  base: "./",
  publicDir: "public",
  plugins: [react()],
  css: { postcss: { plugins: [tailwindcss({ ...tailwind, content: [`${here}/index.html`, `${here}/*.tsx`, `${here}/../src/**/*.{ts,tsx}`] }), autoprefixer()] } },
  build: { outDir: "dist", emptyOutDir: true, sourcemap: false, target: "es2022" },
});
