import type { Config } from "tailwindcss";

/**
 * Every colour is a CSS variable so a brand kit can re-skin the app at runtime
 * without a rebuild (src/branding/css.py injects the 15 brand tokens).
 *
 * The status colours below are NOT in that set, deliberately: a `fail_major`
 * must look like a `fail_major` at every institution. See index.css.
 */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  // Class-based, driven by AppShell's toggle. Media-query-only dark mode would
  // fight an analyst who wants light-on-dark-OS (or the reverse) while reading
  // a 40-page protocol, which is most of what this app is for.
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        border: "hsl(var(--border))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        muted: "hsl(var(--muted))",
        "muted-foreground": "hsl(var(--muted-foreground))",
        primary: "hsl(var(--primary))",
        "primary-foreground": "hsl(var(--primary-foreground))",
        secondary: "hsl(var(--secondary))",
        "secondary-foreground": "hsl(var(--secondary-foreground))",
        accent: "hsl(var(--accent))",
        "accent-foreground": "hsl(var(--accent-foreground))",
        destructive: "hsl(var(--destructive))",
        "destructive-foreground": "hsl(var(--destructive-foreground))",
        surface: "hsl(var(--surface))",
        "surface-alt": "hsl(var(--surface-alt))",

        // Semantic status. Use these, never a raw emerald-*/amber-* class: a
        // hardcoded colour survives re-branding AND survives dark mode, and
        // both of those are bugs.
        success: "hsl(var(--success))",
        "success-foreground": "hsl(var(--success-foreground))",
        warning: "hsl(var(--warning))",
        "warning-foreground": "hsl(var(--warning-foreground))",
        danger: "hsl(var(--danger))",
        "danger-foreground": "hsl(var(--danger-foreground))",
        info: "hsl(var(--info))",
        "info-foreground": "hsl(var(--info-foreground))",

        ring: "hsl(var(--ring))",
        rule: "hsl(var(--rule))",
      },
      borderRadius: {
        // Wired to --radius so a brand kit's radius finally does something.
        // Previously --radius was brand-controlled and every component
        // hardcoded rounded-md, so setting it changed nothing at all.
        lg: "var(--radius)",
        md: "calc(var(--radius) - 2px)",
        sm: "calc(var(--radius) - 4px)",
        DEFAULT: "var(--radius)",
      },
      fontFamily: {
        sans: [
          "var(--font-body)",
          "IBM Plex Sans",
          "ui-sans-serif",
          "-apple-system",
          "BlinkMacSystemFont",
          "sans-serif",
        ],
        heading: [
          "var(--font-heading)",
          "Newsreader",
          "var(--font-body)",
          "Georgia",
          "serif",
        ],
        mono: ["IBM Plex Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      fontSize: {
        // A deliberate scale rather than Tailwind defaults everywhere.
        // `display` is for the one title per page that earns Newsreader.
        display: ["1.875rem", { lineHeight: "2.25rem", letterSpacing: "-0.02em" }],
        title: ["1.375rem", { lineHeight: "1.875rem", letterSpacing: "-0.01em" }],
      },
      keyframes: {
        "fade-in-up": {
          from: { opacity: "0", transform: "translateY(4px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        shimmer: {
          "100%": { transform: "translateX(100%)" },
        },
      },
      animation: {
        // The one orchestrated moment: a panel arriving after a stage runs.
        "fade-in-up": "fade-in-up 220ms ease-out both",
        shimmer: "shimmer 1.6s infinite",
      },
    },
  },
  plugins: [],
} satisfies Config;
