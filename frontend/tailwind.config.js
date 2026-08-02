/** @type {import('tailwindcss').Config} */
// BP Studio design system — Linear/Vercel energy:
//   monochrome neutrals (warm-cool gray) + single user-themable accent (default indigo).
//   Geist sans for body, Geist Mono for code/numbers, Instrument Serif for editorial.
export default {
  darkMode: ["class"],
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    container: {
      center: true,
      padding: "2rem",
      screens: { "2xl": "1400px" },
    },
    extend: {
      colors: {
        // ── Neutrals ────────────────────────────────────────────
        bg: {
          DEFAULT: "var(--c-bg)",
          canvas: "var(--c-bg-canvas)",
          subtle: "var(--c-bg-subtle)",
          muted: "var(--c-bg-muted)",
          elev: "var(--c-bg-elev)",
          overlay: "var(--c-bg-overlay)",
        },
        border: {
          DEFAULT: "var(--c-border)",
          strong: "var(--c-border-strong)",
        },
        ink: {
          DEFAULT: "var(--c-text)",
          muted: "var(--c-text-muted)",
          subtle: "var(--c-text-subtle)",
          faint: "var(--c-text-faint)",
        },
        // ── Accent (themable; default indigo) ───────────────────
        accent: {
          DEFAULT: "var(--c-accent)",
          hover: "var(--c-accent-hover)",
          soft: "var(--c-accent-soft)",
          muted: "var(--c-accent-muted)",
          text: "var(--c-accent-text)",
        },
        // ── Semantic ───────────────────────────────────────────
        success: {
          DEFAULT: "var(--c-success)",
          soft: "var(--c-success-soft)",
        },
        warn: {
          DEFAULT: "var(--c-warn)",
          soft: "var(--c-warn-soft)",
        },
        danger: {
          DEFAULT: "var(--c-danger)",
          soft: "var(--c-danger-soft)",
        },
        info: {
          DEFAULT: "var(--c-info)",
          soft: "var(--c-info-soft)",
        },
        // ── Visibility tiers (load-bearing — never re-color) ────
        viz: {
          private: "var(--c-private)",
          "private-soft": "var(--c-private-soft)",
          followship: "var(--c-followship)",
          "followship-soft": "var(--c-followship-soft)",
          public: "var(--c-public)",
          "public-soft": "var(--c-public-soft)",
        },

        // ── shadcn legacy bridge — keep so existing components don't break.
        // Map them to the new system: shadcn `primary` → ink (the dark default
        // CTA in our system), shadcn `accent` → our soft surface, etc.
        background: "var(--c-bg)",
        foreground: "var(--c-text)",
        primary: {
          DEFAULT: "var(--c-text)",
          foreground: "var(--c-bg)",
        },
        secondary: {
          DEFAULT: "var(--c-bg-muted)",
          foreground: "var(--c-text)",
        },
        muted: {
          DEFAULT: "var(--c-bg-muted)",
          foreground: "var(--c-text-muted)",
        },
        destructive: {
          DEFAULT: "var(--c-danger)",
          foreground: "var(--c-bg)",
        },
        popover: {
          DEFAULT: "var(--c-bg)",
          foreground: "var(--c-text)",
        },
        card: {
          DEFAULT: "var(--c-bg)",
          foreground: "var(--c-text)",
        },
        input: "var(--c-border-strong)",
        ring: "var(--c-accent)",
      },
      fontFamily: {
        sans: ["Geist", "-apple-system", "BlinkMacSystemFont", "system-ui", "sans-serif"],
        serif: ["Instrument Serif", "Times New Roman", "serif"],
        mono: ["Geist Mono", "ui-monospace", "monospace"],
      },
      fontSize: {
        // editorial helpers (kept for hero usage)
        display: ["76px", { lineHeight: "1.02", letterSpacing: "-0.02em" }],
        "display-md": ["44px", { lineHeight: "1.05", letterSpacing: "-0.02em" }],
        "display-sm": ["28px", { lineHeight: "1.1", letterSpacing: "-0.02em" }],
      },
      borderRadius: {
        xs: "4px",
        sm: "6px",
        md: "8px",
        lg: "12px",
        xl: "16px",
        "2xl": "20px",
      },
      // Tailwind's bare `border` utility resolves to colors.gray.200
      // (#e5e7eb — a COOL gray) regardless of the `border` entry in
      // `colors` above. ~158 bare `border`/`border-r`/`border-b` classes in
      // this codebase were therefore rendering cold lines. Invisible on
      // white; obviously wrong on warm stone.
      borderColor: { DEFAULT: "var(--c-border)" },
      // Warm umber shadows (rgb 66 56 44), not pure black — neutral black
      // on a cream ground reads as dirt. Every level is two-layer: a tight
      // contact shadow plus a wide ambient one, so elevation actually
      // registers. The previous scale bottomed out at 0.04 alpha on a white
      // ground, i.e. invisible.
      boxShadow: {
        xs: "0 1px 1.5px rgb(66 56 44 / 0.05)",
        sm: "0 1px 2px rgb(66 56 44 / 0.06), 0 3px 6px -2px rgb(66 56 44 / 0.05)",
        md: "0 2px 3px rgb(66 56 44 / 0.06), 0 8px 20px -4px rgb(66 56 44 / 0.10)",
        lg: "0 4px 6px -1px rgb(66 56 44 / 0.07), 0 18px 40px -10px rgb(66 56 44 / 0.16)",
        xl: "0 8px 12px -2px rgb(66 56 44 / 0.08), 0 36px 72px -18px rgb(66 56 44 / 0.24)",
        glow: "0 0 0 4px color-mix(in oklch, var(--c-accent) 12%, transparent)",
      },
      letterSpacing: {
        tightest: "-0.04em",
      },
      keyframes: {
        "pulse-soft": {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.45" },
        },
        shimmer: {
          "0%": { backgroundPosition: "-200% 0" },
          "100%": { backgroundPosition: "200% 0" },
        },
        "fade-up": {
          "0%": { opacity: "0", transform: "translateY(8px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
      },
      animation: {
        "pulse-soft": "pulse-soft 2s ease-in-out infinite",
        shimmer: "shimmer 2s linear infinite",
        "fade-up": "fade-up 320ms ease-out both",
      },
      backgroundImage: {
        grid:
          "linear-gradient(to right, rgba(0,0,0,0.025) 1px, transparent 1px), linear-gradient(to bottom, rgba(0,0,0,0.025) 1px, transparent 1px)",
        dot: "radial-gradient(circle, rgba(0,0,0,0.08) 1px, transparent 1px)",
      },
      backgroundSize: {
        "grid-32": "32px 32px",
        "dot-18": "18px 18px",
      },
    },
  },
  plugins: [require("tailwindcss-animate")],
};
