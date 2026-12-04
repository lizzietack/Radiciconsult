import type { Config } from "tailwindcss";
import colors from "tailwindcss/colors";

/** Colours come from CSS variables in app/globals.css (one place to change them); see docs/DESIGN.md. */
const v = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}", "./lib/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 950: v("ink-950"), 900: v("ink-900"), 850: v("ink-850"), 800: v("ink-800"), 700: v("ink-700"), 600: v("ink-600") },
        gold: { 300: v("gold-300"), 400: v("gold-400"), 500: v("gold-500"), 600: v("gold-600") },
        bull: v("bull"),
        bear: v("bear"),
        warn: v("warn"),
        // slate-500 lightened so small hint text keeps 4.5:1 contrast on panels (was 3.9:1).
        slate: { ...colors.slate, 500: "#7c8ba1" },
      },
      fontFamily: {
        sans: ['"Fira Sans"', "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ['"Fira Code"', "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      spacing: { header: "3.5rem", sidebar: "15rem" },
    },
  },
  plugins: [],
} satisfies Config;
