/**
 * Sign-in.
 *
 * Split layout: the engraving and the product's claim on one side, the form on
 * the other. The claim is here rather than only on the landing page because
 * this is the screen an analyst sees every morning, and it is the last place
 * to say what the system will and will not do before they start trusting it.
 *
 * The form posts to the existing local-auth endpoint. When AUTH_ENABLED is
 * false — the desktop single-user mode — the console is reachable without it,
 * so this screen says so rather than pretending to guard something.
 */

import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { AuroraField, Guilloche } from "@/components/Ornament";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Alert } from "@/components/ui/alert";

export default function SignInPage() {
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      // `/api/auth/local/login`, not `/api/auth/login`. The route is
      // namespaced because AUTH_MODE decides how sign-in happens: local is
      // username/password (the desktop app), OIDC is a redirect to the IdP
      // and has no POST at all. This page is the local one.
      //
      // Getting it wrong did not 404. The built SPA is mounted at `/`, and
      // Starlette's StaticFiles rejects non-GET before the SPA's 404 fallback
      // runs — so the browser got 405 Method Not Allowed, which points at the
      // verb, the one part that was correct.
      const res = await fetch("/api/auth/local/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      if (!res.ok) {
        const body = await res.text();
        let detail = "Sign-in failed.";
        try {
          detail = JSON.parse(body).detail ?? detail;
        } catch {
          /* keep the default */
        }
        throw new Error(detail);
      }
      navigate("/studies");
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      {/* --- the claim ---------------------------------------------------- */}
      {/* Fixed ink navy rather than bg-primary: --primary is LIFTED in dark
          mode for legibility on a dark ground, which turned this panel pale
          blue and inverted the whole dark-panel/light-form contrast. The
          claim panel is always ink; only the form side follows the theme. */}
      <div
        className="relative hidden overflow-hidden lg:block"
        style={{ backgroundColor: "hsl(211 55% 20%)", color: "white" }}
      >
        <AuroraField className="pointer-events-none absolute inset-0 opacity-60" />
        <Guilloche
          className="pointer-events-none absolute -left-24 top-1/2 h-[42rem] w-[42rem] -translate-y-1/2 text-white"
          opacity={0.28}
          seed={3}
          animate
        />
        <div className="relative z-10 flex h-full flex-col justify-between p-12 text-white">
          <span className="font-heading text-lg font-semibold">IRB Explorer</span>
          <div>
            <h1 className="max-w-md font-heading text-4xl leading-tight">
              Every submission, against every criterion.
            </h1>
            <p className="mt-4 max-w-md text-sm leading-relaxed opacity-80">
              Every finding carries the quotation it rests on and a citation
              that resolves against a pinned copy of 45 CFR 46. Nothing is
              determined without a person.
            </p>
          </div>
          <p className="text-xs opacity-60">
            Advisory only. Determinations are made by human reviewers.
          </p>
        </div>
      </div>

      {/* --- the form ----------------------------------------------------- */}
      <div className="flex items-center justify-center bg-background p-8">
        <form onSubmit={submit} className="w-full max-w-sm space-y-5">
          <div>
            <h2 className="font-heading text-title">Sign in</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              Use your institutional account.
            </p>
          </div>

          {error && <Alert tone="fail" title="Could not sign in">{error}</Alert>}

          <div className="space-y-1.5">
            <Label htmlFor="username">Username</Label>
            <Input
              id="username"
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              required
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="password">Password</Label>
            <Input
              id="password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>

          <Button type="submit" className="w-full" size="lg" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </Button>

          <p className="text-center text-xs text-muted-foreground">
            Running single-user on the desktop?{" "}
            <Link to="/studies" className="underline underline-offset-2">
              Continue to the console
            </Link>
          </p>
        </form>
      </div>
    </div>
  );
}
