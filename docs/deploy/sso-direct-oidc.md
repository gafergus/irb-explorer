# SSO setup — direct OIDC

Use this path when the partner IdP speaks OIDC natively (Entra ID,
Okta, Auth0, modern Keycloak). The bundled Authentik service stays
running but is unused by the app — you point IRB Explorer at the
partner IdP's issuer directly.

## What the partner IdP team needs to know

- Application type: **Web app (confidential client)**
- Redirect URI: `https://<APP_HOSTNAME>/api/auth/callback`
- Required scopes: `openid email profile`
- Required claims in ID token: `sub`, `email`. Optional but useful:
  `name`, `institution` (a custom claim — fall back is the email domain).
- Sign-out URL (optional): `https://<APP_HOSTNAME>/`

## After the partner registers the app

You'll receive:
- An **issuer URL** (e.g. `https://login.partner.edu/realms/main`)
- A **client ID**
- A **client secret**

Sign in to the IRB admin panel and:

1. Open the **Authentication** tab.
2. Set **Mode** to **Direct OIDC**.
3. Paste the issuer URL, client ID, and client secret.
4. (Optional) Set **Allowed email pattern** to a regex constraining
   acceptable emails — e.g. `.*@partner\.edu$`.
5. (Optional) Add additional **Admin emails**; these accounts are
   promoted to admin on their first successful sign-in.
6. Click **Save**.

## Verify

1. Sign out of the IRB app (clear cookies if necessary).
2. Hit `https://<APP_HOSTNAME>/` — you should be redirected to the
   partner IdP.
3. Sign in with a known institutional account.
4. After redirect back, open **Admin → Users** in the panel. The new
   user appears with their institution populated.

## Common errors

- **"OIDC discovery fetch failed"** → the issuer URL is wrong or the
  app host can't reach the IdP over HTTPS. Test with
  `curl https://<issuer>/.well-known/openid-configuration` from inside
  the app container.
- **"Token is missing the `email` claim"** → the partner IdP isn't
  releasing the email scope. Have them add `email` to the default
  scopes for the client.
- **403 after sign-in** → the user's email doesn't match the
  configured `allowed_email_pattern`, or the configured
  `BOOTSTRAP_ADMIN_EMAIL` already created an admin and this user has
  no admin role yet. Promote them via **Admin → Users**.
