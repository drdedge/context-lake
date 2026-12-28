/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        obsidian: {
          canvas: "rgb(var(--c-obsidian-canvas) / <alpha-value>)",
          surface: "rgb(var(--c-obsidian-surface) / <alpha-value>)",
          elevated: "rgb(var(--c-obsidian-elevated) / <alpha-value>)",
          hover: "rgb(var(--c-obsidian-hover) / <alpha-value>)",
        },
        ink: {
          strong: "rgb(var(--c-ink-strong) / <alpha-value>)",
          primary: "rgb(var(--c-ink-primary) / <alpha-value>)",
          soft: "rgb(var(--c-ink-soft) / <alpha-value>)",
          soft2: "rgb(var(--c-ink-soft2) / <alpha-value>)",
          secondary: "rgb(var(--c-ink-secondary) / <alpha-value>)",
          muted: "rgb(var(--c-ink-muted) / <alpha-value>)",
        },
        diag: {
          upstream: "rgb(var(--c-diag-upstream) / <alpha-value>)",
          "upstream-soft": "rgb(var(--c-diag-upstream-soft) / <alpha-value>)",
          downstream: "rgb(var(--c-diag-downstream) / <alpha-value>)",
          "downstream-soft": "rgb(var(--c-diag-downstream-soft) / <alpha-value>)",
          conflict: "rgb(var(--c-diag-conflict) / <alpha-value>)",
          "conflict-soft": "rgb(var(--c-diag-conflict-soft) / <alpha-value>)",
          approved: "rgb(var(--c-diag-approved) / <alpha-value>)",
          quarantine: "rgb(var(--c-diag-downstream) / <alpha-value>)",
        },
        accent: {
          DEFAULT: "rgb(var(--c-accent) / <alpha-value>)",
          hover: "rgb(var(--c-accent-hover) / <alpha-value>)",
          ink: "rgb(var(--c-accent-ink) / <alpha-value>)",
        },
        series: {
          1: "rgb(var(--c-series-1) / <alpha-value>)",
          2: "rgb(var(--c-series-2) / <alpha-value>)",
        },
        tint: {
          accent: "rgb(var(--c-tint-accent) / <alpha-value>)",
          conflict: "rgb(var(--c-tint-conflict) / <alpha-value>)",
          approved: "rgb(var(--c-tint-approved) / <alpha-value>)",
          warn: "rgb(var(--c-tint-warn) / <alpha-value>)",
        },
        line: "rgb(var(--c-line) / <alpha-value>)",
        focus: "rgb(var(--c-focus) / <alpha-value>)",
      },
      fontFamily: {
        sans: [
          "Inter Variable",
          "Inter",
          "-apple-system",
          "BlinkMacSystemFont",
          "SF Pro Text",
          "Segoe UI",
          "Roboto",
          "sans-serif",
        ],
        mono: [
          "JetBrains Mono",
          "SF Mono",
          "Cascadia Code",
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "monospace",
        ],
      },
    },
  },
  plugins: [],
};
