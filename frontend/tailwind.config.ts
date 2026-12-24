import type { Config } from "tailwindcss";
import plugin from "tailwindcss/plugin";

/**
 * The startIN design tokens. Values live in src/app/globals.css as CSS
 * variables, so that inline SVG and the 3D scene read the same ones.
 */
const rgb = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    // `desk` is where the Command Center has room for the stage and the activity side by side.
    screens: { sm: "640px", md: "768px", lg: "1024px", desk: "1180px", xl: "1280px", "2xl": "1536px" },
    extend: {
      colors: {
        ink: {
          DEFAULT: rgb("ink"),
          side: rgb("ink-side"),
          panel: rgb("ink-panel"),
          raised: rgb("ink-raised"),
          tile: rgb("ink-tile"),
          strong: rgb("ink-strong"),
        },
        ivory: {
          DEFAULT: rgb("ivory"),
          bright: rgb("ivory-bright"),
          soft: rgb("ivory-soft"),
          mute: rgb("ivory-mute"),
        },
        lime: { DEFAULT: rgb("lime"), deep: rgb("lime-deep") },
        coral: rgb("coral"),
        violet: rgb("violet"),
        amber: rgb("amber"),
        danger: rgb("danger"),
        line: "rgb(var(--ivory) / 0.09)",
        "line-strong": "rgb(var(--ivory) / 0.18)",
      },
      fontFamily: {
        sans: ["Hanken Grotesk Variable", "system-ui", "sans-serif"],
        serif: ["Newsreader Variable", "Georgia", "serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      fontSize: {
        "2xs": ["0.6875rem", { lineHeight: "1rem" }],
        xs: ["0.75rem", { lineHeight: "1.125rem" }],
        sm: ["0.8125rem", { lineHeight: "1.25rem" }],
        base: ["0.9375rem", { lineHeight: "1.5rem" }],
        lg: ["1.0625rem", { lineHeight: "1.6rem" }],
        xl: ["1.3125rem", { lineHeight: "1.75rem", letterSpacing: "-0.01em" }],
        "2xl": ["1.75rem", { lineHeight: "2.1rem", letterSpacing: "-0.018em" }],
        "3xl": ["2.375rem", { lineHeight: "2.6rem", letterSpacing: "-0.025em" }],
        display: [
          "clamp(2.1rem, 1.1rem + 2.6vw, 3.9rem)",
          { lineHeight: "1.02", letterSpacing: "-0.035em" },
        ],
      },
      borderRadius: { tile: "0.625rem", panel: "1rem" },
      boxShadow: {
        lift: "0 24px 60px -20px rgb(0 0 0 / 0.75)",
      },
      transitionTimingFunction: { orbit: "cubic-bezier(0.22, 1, 0.36, 1)" },
      keyframes: {
        breathe: { "0%, 100%": { opacity: "1" }, "50%": { opacity: "0.35" } },
        travel: { to: { "stroke-dashoffset": "-100" } },
        sheen: { from: { backgroundPosition: "200% 0" }, to: { backgroundPosition: "-200% 0" } },
      },
      animation: {
        breathe: "breathe 1.6s ease-in-out infinite",
        travel: "travel 1.8s linear infinite",
        sheen: "sheen 1.8s linear infinite",
      },
    },
  },
  // `short`: laptop screens, where the headline gives its height to the agents.
  // `narrow`: a composer without the width for one row, on a phone or in a column.
  plugins: [
    plugin(({ addVariant }) => {
      addVariant("short", "@media (max-height: 799px)");
      addVariant("narrow", "@container (max-width: 34rem)");
    }),
  ],
};
export default config;
