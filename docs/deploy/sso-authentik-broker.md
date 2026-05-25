# SSO setup — Authentik as SAML→OIDC broker

Use this path when the partner IdP only speaks SAML (Shibboleth, ADFS,
many older institutional IdPs). The bundled Authentik service federates
to the partner IdP over SAML and exposes a consistent OIDC face to IRB
Explorer.

## Architecture

```
   Partner IdP ──SAML──► Authentik ──OIDC──► IRB Explorer app
```

## Steps

### 1. Stand up the OIDC provider in Authentik (IRB-side)

In the Authentik admin UI (`https://<APP_HOSTNAME>/if/admin/`):

1. **Applications → Providers → Create → OAuth2/OpenID Provider**:
   - Name: `irb-explorer`
   - Authorization flow: `default-provider-authorization-implicit-consent`
   - Client type: `Confidential`
   - Redirect URIs (one per line):
     `https://<APP_HOSTNAME>/api/auth/callback`
   - Signing key: `authentik Self-signed Certificate`
2. **Applications → Applications → Create**:
   - Name: `IRB Explorer`
   - Slug: `irb-explorer`
   - Provider: the one created above
3. Note the **Issuer URL**, **Client ID**, and **Client Secret** from
   the provider detail page.

### 2. Add the partner IdP as a SAML source

In Authentik:

1. **Directory → Federation & Social login → Create → SAML Source**:
   - Name: descriptive, e.g. `Partner SSO`
   - Slug: `partner-sso`
   - Pre-authentication flow: `default-source-pre-authentication`
   - Authentication flow: `default-source-authentication`
   - Enrollment flow: `default-source-enrollment`
   - SSO URL: from the partner IdP's metadata
   - Issuer: from the partner IdP's metadata
   - Binding: `Redirect` (most common)
   - Signing certificate: paste the partner IdP's signing cert
2. Save. Authentik exposes our SP metadata at
   `https://<APP_HOSTNAME>/source/saml/partner-sso/metadata/` — send
   that URL to the partner SSO admin so they can register us.

### 3. Map SAML attributes

In **Directory → Property mappings**, create:
- `eduPersonPrincipalName → username`
- `mail → email`
- `displayName → name`
- (Optional) `eduPersonAffiliation → institution`

Attach these to the SAML source.

### 4. Point IRB Explorer at Authentik

Sign in to the IRB admin panel → **Authentication** tab:

1. **Mode**: `Authentik (bundled broker)`
2. **OIDC issuer**:
   `https://<APP_HOSTNAME>/application/o/irb-explorer/`
3. **OIDC client ID** and **secret** from step 1.
4. Save.

### 5. Verify end-to-end

1. Sign out, clear cookies, hit `https://<APP_HOSTNAME>/`.
2. Pick the partner SAML source from Authentik's sign-in screen.
3. Land on the partner IdP, authenticate, get redirected back.
4. Open **Admin → Users** — the new user appears with `institution`
   populated from the SAML attribute mapping.

## Troubleshooting

- **"Token is missing the `email` claim"** → SAML attribute mapping for
  `email` is missing or not attached to the source.
- **Partner IdP rejects our SP metadata** → some IdPs require the SP
  to publish a signing cert. In Authentik provider settings, set
  **Signing cert** to a real cert and re-publish metadata.
- **Loop between IdP and Authentik** → clock skew. Both must be within
  ~5 minutes of NTP.
