/**
 * Sign-in.
 *
 * Split layout: the engraving and the product's claim on one side, the form on
 * the other. The claim is here rather than only on the landing page because
 * this is the screen an analyst sees every morning, and it is the last place
 * to say what the system will and will not do before they start trusting it.
 *
 * Which door renders is asked of the server (`GET /api/auth/provider`), not
 * guessed from a build flag: `mock` and `oidc` are both a redirect to
 * `/api/auth/login` (a real navigation — that endpoint answers with a 302,
 * not JSON), and `local` is the username/password form the desktop app's
 * offline credential uses. A demo that could silently exercise a different
 * path from the one that ships would defeat the point of rehearsing it, so
 * the active provider is named on the page (`data-testid="active-provider"`)
 * rather than only implied by which control appears.
 */

import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { AuroraField, Guilloche } from "@/components/Ornament";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Alert } from "@/components/ui/alert";
import { useProviderInfo, useSetupFirstAdmin } from "@/hooks/useAdmin";
import type { AuthProvider } from "@/api/admin";

const PROVIDER_NAMES: Record<AuthProvider, string> = {
  mock: "the demo identity provider",
  oidc: "your institution's identity provider",
  local: "a local account",
};

export function SignInPage() {
  const providerQ = useProviderInfo();
  const provider = providerQ.data?.provider ?? null;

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
          <span className="font-heading text-lg font-semibold">VIA — Virtual IRB Assistant</span>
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
        <div className="w-full max-w-sm space-y-5">
          <div>
            <h2 className="font-heading text-title">Sign in</h2>
            <p
              data-testid="active-provider"
              className="mt-1 text-sm text-muted-foreground"
            >
              {provider
                ? `Signing in with ${provider} — ${PROVIDER_NAMES[provider] ?? provider}.`
                : "Checking how this install signs people in…"}
            </p>
          </div>

          {providerQ.error && (
            <Alert tone="fail" title="Could not reach the sign-in service">
              {String(providerQ.error)}
            </Alert>
          )}

          {provider === "local" && <LocalSignInForm />}
          {(provider === "mock" || provider === "oidc") && (
            <FederatedSignIn
              provider={provider}
              setupRequired={!!providerQ.data?.setup_required}
            />
          )}
        </div>
      </div>
    </div>
  );
}

export default SignInPage;

// --- local (username/password) ----------------------------------------------

function LocalSignInForm() {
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
      // namespaced because the auth PROVIDER decides how sign-in happens:
      // local is username/password (the desktop app), mock/oidc are a
      // redirect to the IdP and have no POST at all.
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
    <form onSubmit={submit} className="space-y-5">
      <p className="text-sm text-muted-foreground">
        Use your institutional account.
      </p>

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
  );
}

// --- mock / oidc (federated redirect) ---------------------------------------

/**
 * One button, whichever of the two federated providers is active: both are a
 * redirect to `/api/auth/login`, and neither has anything else for this page
 * to render. A plain navigation, not a fetch — the endpoint answers with a
 * 302, and a `fetch()` would just follow it invisibly instead of taking the
 * browser to the IdP.
 */
function FederatedSignIn({
  provider,
  setupRequired,
}: {
  provider: "mock" | "oidc";
  setupRequired: boolean;
}) {
  return (
    <div className="space-y-5">
      <p className="text-sm text-muted-foreground">
        {provider === "mock"
          ? "This is a demo install. Sign in through the bundled identity provider."
          : "Sign in through your institution's identity provider."}
      </p>

      <Button
        type="button"
        className="w-full"
        size="lg"
        onClick={() => {
          window.location.href = "/api/auth/login";
        }}
      >
        Sign in
      </Button>

      {setupRequired && <FirstRunSetup />}
    </div>
  );
}

/** Mock provider, first run only — 404s permanently once any user exists
 * (`_setup_is_open`). Creates the first admin, who then signs in the same
 * way everyone after them does: through the button above. */
function FirstRunSetup() {
  const setupMut = useSetupFirstAdmin();
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await setupMut.mutateAsync({
        email,
        password,
        display_name: displayName || null,
      });
      setDone(true);
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    }
  }

  if (done) {
    return (
      <Alert tone="pass" title="Admin account created">
        Sign in above with the credentials you just set.
      </Alert>
    );
  }

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="text-xs text-muted-foreground underline underline-offset-2"
      >
        First time setting this up? Create the first admin account.
      </button>
    );
  }

  return (
    <form
      onSubmit={submit}
      className="space-y-3 rounded-md border border-border p-4"
    >
      <p className="text-xs text-muted-foreground">
        This creates the first administrator, once. It stops working the
        moment any account exists.
      </p>
      {error && <Alert tone="fail" title="Could not create the account">{error}</Alert>}
      <div className="space-y-1">
        <Label htmlFor="setup-email">Email</Label>
        <Input
          id="setup-email"
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          required
        />
      </div>
      <div className="space-y-1">
        <Label htmlFor="setup-display-name">Display name</Label>
        <Input
          id="setup-display-name"
          value={displayName}
          onChange={(e) => setDisplayName(e.target.value)}
        />
      </div>
      <div className="space-y-1">
        <Label htmlFor="setup-password">Password</Label>
        <Input
          id="setup-password"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
      </div>
      <Button type="submit" size="sm" disabled={setupMut.isPending}>
        {setupMut.isPending ? "Creating…" : "Create admin account"}
      </Button>
    </form>
  );
}
