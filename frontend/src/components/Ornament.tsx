/**
 * Generated background imagery.
 *
 * The desktop build runs OFFLINE inside a signed .app, so photography from a
 * CDN is not an option — a hero image that 404s in the shipped product is
 * worse than no hero image. Everything here is inline SVG and CSS: no network,
 * no assets to bundle, no licensing, and it scales to any viewport.
 *
 * The motif is a guilloché — the engraved interference pattern used on
 * banknotes, share certificates, and diplomas. It is the visual language of
 * documents that have to be trusted and cannot be casually reproduced, which
 * is exactly what this product is for. It is also, usefully, nothing like the
 * gradient blob every SaaS landing page opens with.
 */

export function Guilloche({
  className,
  opacity = 0.5,
  seed = 0,
  animate = false,
}: {
  className?: string;
  opacity?: number;
  seed?: number;
  /** Draw the engraving in, then rotate it slowly. */
  animate?: boolean;
}) {
  // Two rose curves at slightly different frequencies produce the interference
  // pattern engraving uses. Computed once at module scope per seed.
  const paths = buildGuilloche(seed);
  return (
    <svg
      className={className}
      viewBox="0 0 600 600"
      fill="none"
      aria-hidden="true"
      style={{ opacity }}
    >
      <defs>
        <linearGradient id={`g-fade-${seed}`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="currentColor" stopOpacity="0.9" />
          <stop offset="60%" stopColor="currentColor" stopOpacity="0.35" />
          <stop offset="100%" stopColor="currentColor" stopOpacity="0" />
        </linearGradient>
      </defs>
      <g className={animate ? "guilloche-spin" : undefined}>
        {paths.map((d, i) => (
          <path
            key={i}
            d={d}
            stroke={`url(#g-fade-${seed})`}
            strokeWidth="0.5"
            fill="none"
            // The engraving DRAWS ITSELF: each ring is one long path, so a
            // dashoffset sweep traces it the way a rose engine cuts one.
            // Rings start staggered so it reads as a machine working, not a
            // page fading in.
            className={animate ? "guilloche-draw" : undefined}
            style={
              animate
                ? ({ animationDelay: `${i * 260}ms` } as React.CSSProperties)
                : undefined
            }
          />
        ))}
      </g>
    </svg>
  );
}

function buildGuilloche(seed: number): string[] {
  const paths: string[] = [];
  const rings = 5;
  for (let r = 0; r < rings; r++) {
    const R = 120 + r * 42;
    const petals = 7 + seed + r;
    const wobble = 26 - r * 2;
    const pts: string[] = [];
    for (let t = 0; t <= 360; t += 1.5) {
      const rad = (t * Math.PI) / 180;
      const radius = R + wobble * Math.cos(petals * rad);
      const x = 300 + radius * Math.cos(rad);
      const y = 300 + radius * Math.sin(rad);
      pts.push(`${x.toFixed(1)},${y.toFixed(1)}`);
    }
    paths.push(`M${pts.join(" L")} Z`);
  }
  return paths;
}

/**
 * A soft field of colour behind a hero.
 *
 * Two offset radial gradients rather than one, so the light has a direction
 * instead of sitting flat in the middle of the box.
 */
export function AuroraField({ className }: { className?: string }) {
  return (
    <div className={className} aria-hidden="true">
      <div
        className="absolute -left-40 -top-40 h-[38rem] w-[38rem] rounded-full blur-3xl"
        style={{
          background:
            "radial-gradient(circle at 50% 50%, hsl(var(--primary) / 0.28), transparent 65%)",
        }}
      />
      <div
        className="absolute -bottom-52 -right-32 h-[34rem] w-[34rem] rounded-full blur-3xl"
        style={{
          background:
            "radial-gradient(circle at 50% 50%, hsl(var(--warning) / 0.18), transparent 62%)",
        }}
      />
    </div>
  );
}

/**
 * A hairline grid, the way a regulatory form is ruled.
 *
 * Masked to fade out so it reads as paper texture rather than a table.
 */
export function RuledPaper({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={className}
      style={{
        backgroundImage:
          "linear-gradient(hsl(var(--rule) / 0.55) 1px, transparent 1px)," +
          "linear-gradient(90deg, hsl(var(--rule) / 0.4) 1px, transparent 1px)",
        backgroundSize: "100% 2.25rem, 4rem 100%",
        maskImage:
          "radial-gradient(ellipse 80% 60% at 50% 35%, black 20%, transparent 78%)",
        WebkitMaskImage:
          "radial-gradient(ellipse 80% 60% at 50% 35%, black 20%, transparent 78%)",
      }}
    />
  );
}
