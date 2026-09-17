"""Desktop first-run setup: create the local admin account, then capture the
SME's Anthropic key (or offline choice).

Two routers, both mounted only when ``AUTH_MODE=local`` (src/app.py):
- ``router`` (``/api/desktop``): JSON status + setup-admin + configure
  endpoints.
- ``setup_router`` (root ``/setup``): a self-contained two-step HTML setup
  screen shown on first launch, before the React app, so a non-technical SME
  can create the admin account and paste their key or choose offline.
  Registered ahead of the SPA static mount so ``/setup`` resolves.

``POST /setup-admin`` is self-closing — it 409s once any user row exists.
It is not a standing unauthenticated admin-creation endpoint.
"""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse

from auth import local as local_auth
from auth.dependency import AuthUser, get_current_user
from db.session import SessionLocal
from desktop import config_store

router = APIRouter(prefix="/api/desktop", tags=["desktop"])
setup_router = APIRouter(tags=["desktop"])


def _has_valid_session(request: Request) -> bool:
    """True when the request carries a live local session cookie.

    The setup gate uses this to tell an unauthenticated returning user (session
    expired, cookie cleared, or admin created out-of-band) apart from a genuine
    first run. Without it there is no way back in once an admin row exists — the
    app 401s everywhere and setup-admin 409s. See the login step in the gate.
    """
    token = request.cookies.get(local_auth.SESSION_COOKIE_NAME)
    if not token:
        return False
    with SessionLocal() as session:
        return local_auth.get_user_by_session_token(token, session) is not None


@router.get("/status")
def status(request: Request) -> dict:
    has_session = _has_valid_session(request)
    result = {
        "configured": config_store.is_configured(),
        "admin_exists": config_store.admin_exists(),
        "has_session": has_session,
    }
    # Before sign-in the setup gate only needs to know which screen to show.
    # Do not disclose whether this account uses a cloud key or offline mode to
    # any local process that can reach the desktop port.
    if has_session:
        result["offline"] = config_store.is_offline()
        result["has_key"] = config_store.load_api_key() is not None
    return result


@router.post("/setup-admin")
def setup_admin(payload: dict = Body(...)) -> JSONResponse:
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
    with SessionLocal() as session:
        try:
            user = local_auth.create_local_admin(username, password, session)
        except LookupError:
            return JSONResponse(
                {"ok": False, "error": "An admin account already exists."},
                status_code=409,
            )
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

        token = local_auth.create_session(user.id, session)

    response = JSONResponse({"ok": True})
    local_auth.set_session_cookie(response, token)
    return response


@router.post("/configure")
def configure(
    _user: Annotated[AuthUser, Depends(get_current_user)],
    payload: dict = Body(...),
) -> JSONResponse:
    mode = payload.get("mode")
    if mode == "offline":
        config_store.set_offline()
        config_store.apply_to_env()
        return JSONResponse({"ok": True, "mode": "offline"})
    if mode == "key":
        key = (payload.get("api_key") or "").strip()
        if not key.startswith("sk-"):
            return JSONResponse(
                {"ok": False, "error": "That doesn't look like an Anthropic API key (should start with 'sk-')."},
                status_code=400,
            )
        config_store.save_api_key(key)
        config_store.apply_to_env()
        return JSONResponse({"ok": True, "mode": "key"})
    return JSONResponse({"ok": False, "error": "Unknown mode."}, status_code=400)


_SETUP_HTML = """<!doctype html><html><head><meta charset="utf-8">
<title>Set up VIA</title>
<style>
  :root { color-scheme: light dark; }
  * { box-sizing: border-box; }
  body { font: 15px/1.5 -apple-system, "SF Pro Text", system-ui, sans-serif;
         margin: 0; min-height: 100vh; display: grid; place-items: center;
         background: #0d1117; color: #e6edf3; }
  .card { width: 560px; max-width: 92vw; background: #161b22; border: 1px solid #21262d;
          border-radius: 14px; padding: 34px 36px; box-shadow: 0 20px 60px #0007; }
  .step { display: none; }
  .step.active { display: block; }
  h1 { font-size: 22px; margin: 0 0 4px; }
  .sub { color: #9aa7b4; margin: 0 0 22px; font-size: 14px; }
  label { display:block; font-weight:600; font-size:13px; margin: 14px 0 6px; }
  input { width:100%; padding:11px 12px; border-radius:8px; border:1px solid #30363d;
          background:#0d1117; color:#e6edf3; font: 14px "SF Mono", ui-monospace, monospace; }
  input:focus { outline:none; border-color:#1f6feb; }
  .btn { margin-top:18px; width:100%; padding:12px; border:0; border-radius:8px;
         background:#238636; color:#fff; font-size:15px; font-weight:600; cursor:pointer; }
  .btn:disabled { opacity:.6; cursor:default; }
  .alt { margin-top:14px; text-align:center; }
  .alt a { color:#58a6ff; cursor:pointer; font-size:13px; text-decoration:none; }
  .note { margin-top:20px; font-size:12px; color:#7d8590; border-top:1px solid #21262d; padding-top:14px; }
  .err { color:#ff7b72; font-size:13px; margin-top:10px; min-height:18px; }
  .badge { display:inline-block; background:#1f6feb22; color:#58a6ff; border:1px solid #1f6feb55;
           border-radius:999px; font-size:11px; padding:2px 9px; margin-bottom:14px; }
</style></head>
<body>
  <div class="card">
    <div id="step-admin" class="step">
      <div class="badge">First-run setup · step 1 of 2</div>
      <h1>Create the admin account</h1>
      <p class="sub">This is the only account on this Mac. It has full access to the admin panel
        (users, retention, ML packs, and more). Choose your own username and password — nothing is
        pre-filled, and nothing ships with a known default.</p>

      <label for="username">Username</label>
      <input id="username" type="text" autocomplete="username" spellcheck="false">
      <label for="password">Password</label>
      <input id="password" type="password" autocomplete="new-password">
      <label for="password2">Confirm password</label>
      <input id="password2" type="password" autocomplete="new-password">
      <div class="err" id="err-admin"></div>
      <button class="btn" id="save-admin">Create admin account</button>

      <div class="note">Forgot it later? Quit the app and run it with <code>--reset-admin</code> to
        start over — see the docs.</div>
    </div>

    <div id="step-login" class="step">
      <div class="badge">Sign in</div>
      <h1>Welcome back</h1>
      <p class="sub">This Mac already has an admin account. Sign in to continue.</p>

      <label for="login-username">Username</label>
      <input id="login-username" type="text" autocomplete="username" spellcheck="false">
      <label for="login-password">Password</label>
      <input id="login-password" type="password" autocomplete="current-password">
      <div class="err" id="err-login"></div>
      <button class="btn" id="do-login">Sign in</button>

      <div class="note">Forgot the password? Quit the app and run it once with
        <code>--reset-admin</code> to start over — see the docs.</div>
    </div>

    <div id="step-key" class="step">
      <div class="badge">First-run setup · step 2 of 3</div>
      <h1>Connect an LLM</h1>
      <p class="sub">To run the full review pipeline (jurisdictional gates, triage, and §46.111
        review), paste your Anthropic API key. It's stored on this Mac and sent only over
        HTTPS — documents are de-identified before any call.</p>

      <label for="key">Anthropic API key</label>
      <input id="key" type="password" placeholder="sk-ant-…" autocomplete="off" spellcheck="false">
      <div class="err" id="err-key"></div>
      <button class="btn" id="save-key">Save &amp; continue</button>

      <div class="alt"><a id="offline">Skip — run offline (de-identification only)</a></div>

      <div class="note">You can change this later in <b>Admin → Environment</b>. No key is bundled
        in the app.</div>
    </div>

    <!-- Step 3 tells the analyst what else exists and where it lives. It does
         NOT accept an upload.

         Installing a pack means extracting an archive onto disk, and this page
         runs before anyone has signed in. An unauthenticated install endpoint
         would be an arbitrary-write hole reachable by anything that can talk
         to the local port — a bad trade for saving two clicks. The packs
         install from Admin → Content → Components, behind the admin gate,
         and the dashboard checklist keeps offering them until they are done.
         See src/api/onboarding.py. -->
    <div id="step-packs" class="step">
      <div class="badge">First-run setup · step 3 of 3</div>
      <h1>Optional components</h1>
      <p class="sub">The app works now. Three optional downloads make it work better, and
        nothing here is required to run a review — each one degrades rather than blocks.</p>

      <div class="note" style="text-align:left">
        <b>Document parser</b> — higher-fidelity PDFs, tables and scans.<br>
        <b>Knowledge-base search</b> — institution documents can be uploaded without it,
        but searches return nothing until it is installed.<br>
        <b>Dictation</b> — only if analysts want to speak their feedback.
      </div>

      <button class="btn" id="go-app">Open the app</button>

      <div class="note">Install them any time from <b>Admin → Content → Components</b>
        (“Install from file…”). The dashboard lists whatever is still missing, so this is
        not your only chance.</div>
    </div>
  </div>
<script nonce="__CSP_NONCE__">
  const steps = {
    admin: document.getElementById('step-admin'),
    login: document.getElementById('step-login'),
    key: document.getElementById('step-key'),
    packs: document.getElementById('step-packs'),
  };
  function show(name) {
    for (const k in steps) steps[k].classList.toggle('active', k === name);
  }

  // The single front door. Decide what the user needs based on server state:
  //   no admin        → create it
  //   admin, no session → sign in  (returning user; expired/cleared cookie)
  //   authed, no key  → connect an LLM
  //   authed + ready  → into the app
  async function route() {
    let j = {};
    try { j = await (await fetch('/api/desktop/status')).json(); }
    catch (e) { show('admin'); return; }
    if (!j.admin_exists) { show('admin'); }
    else if (!j.has_session) { show('login'); }
    else if (!j.configured) { show('key'); }
    else { window.location.href = '/'; }
  }
  route();

  document.getElementById('go-app').onclick = () => { window.location.href = '/'; };

  const errAdmin = document.getElementById('err-admin');
  const saveAdmin = document.getElementById('save-admin');
  saveAdmin.onclick = async () => {
    errAdmin.textContent = '';
    const username = document.getElementById('username').value.trim();
    const password = document.getElementById('password').value;
    const password2 = document.getElementById('password2').value;
    if (!username || !password) { errAdmin.textContent = 'Choose a username and password.'; return; }
    if (password !== password2) { errAdmin.textContent = 'Passwords do not match.'; return; }
    saveAdmin.disabled = true;
    const r = await fetch('/api/desktop/setup-admin', {method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({username, password})});
    const j = await r.json().catch(() => ({}));
    // setup-admin sets the session cookie on success, so route() lands on the key step.
    if (r.ok && j.ok) { saveAdmin.disabled = false; route(); }
    else { errAdmin.textContent = j.error || 'Something went wrong.'; saveAdmin.disabled = false; }
  };

  const errLogin = document.getElementById('err-login');
  const doLogin = document.getElementById('do-login');
  doLogin.onclick = async () => {
    errLogin.textContent = '';
    const username = document.getElementById('login-username').value.trim();
    const password = document.getElementById('login-password').value;
    if (!username || !password) { errLogin.textContent = 'Enter your username and password.'; return; }
    doLogin.disabled = true;
    const r = await fetch('/api/auth/local/login', {method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({username, password})});
    if (r.ok) { doLogin.disabled = false; route(); }
    else {
      const j = await r.json().catch(() => ({}));
      errLogin.textContent = j.detail || 'Sign-in failed.';
      doLogin.disabled = false;
    }
  };
  document.getElementById('login-password').addEventListener('keydown',
    e => { if (e.key === 'Enter') doLogin.click(); });

  const errKey = document.getElementById('err-key');
  async function configure(body){
    errKey.textContent = '';
    const r = await fetch('/api/desktop/configure', {method:'POST',
      headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
    const j = await r.json().catch(()=>({}));
    if (r.ok && j.ok) { show('packs'); }
    else { errKey.textContent = j.error || 'Something went wrong.'; saveKey.disabled = false; }
  }
  const saveKey = document.getElementById('save-key');
  saveKey.onclick = () => {
    const key = document.getElementById('key').value.trim();
    if (!key) { errKey.textContent = 'Please paste your API key, or choose offline.'; return; }
    saveKey.disabled = true; configure({mode:'key', api_key:key});
  };
  document.getElementById('key').addEventListener('keydown', e => { if(e.key==='Enter') saveKey.click(); });
  document.getElementById('offline').onclick = () => configure({mode:'offline'});
</script>
</body></html>"""


@setup_router.get("/setup", response_class=HTMLResponse, include_in_schema=False)
def setup_page() -> HTMLResponse:
    nonce = secrets.token_urlsafe(24)
    html = _SETUP_HTML.replace("__CSP_NONCE__", nonce)
    return HTMLResponse(
        html,
        headers={
            "Content-Security-Policy": (
                "default-src 'self'; base-uri 'none'; object-src 'none'; "
                "frame-ancestors 'none'; form-action 'self'; "
                f"script-src 'self' 'nonce-{nonce}'; style-src 'self' 'unsafe-inline'"
            )
        },
    )
