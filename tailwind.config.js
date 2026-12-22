/** @type {import('tailwindcss').Config} */

// Semantic colours of the Arrakis design system. Each one points to a CSS
// variable from app/static/css/tokens.css, so the light and dark themes
// switch with <html data-theme="…"> and no extra classes.
const token = (name) => `var(--${name})`;

const semanticColors = Object.fromEntries(
  [
    "bg", "surface", "surface-muted", "border", "border-strong",
    "text", "text-label", "text-muted", "link", "link-hover",
    "accent", "accent-soft", "primary", "primary-end", "on-primary",
    "danger", "danger-bg", "danger-border", "success", "success-bg",
    "warning", "warning-bg", "info", "header-start",
  ].map((name) => [name, token(name)])
);

module.exports = {
  content: [
    "./app/templates/**/*.html",
  ],
  theme: {
    extend: {
      // Added to the default palette: admin/metrics still uses gray/blue/…
      colors: semanticColors,
      // Plain `border` / `divide-y` without a colour class. The fallbacks keep
      // admin/metrics (which does not load tokens.css) as it was.
      borderColor: { DEFAULT: "var(--border, #e5e7eb)" },
      fontFamily: {
        sans: ["var(--font-sans, ui-sans-serif, system-ui, sans-serif)"],
        display: ["var(--font-display, ui-sans-serif, system-ui, sans-serif)"],
      },
    },
  },
  plugins: [],
}
