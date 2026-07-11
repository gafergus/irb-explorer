"""Desktop first-run setup: capture the SME's Anthropic key (or offline choice).

Two routers:
- ``router`` (``/api/desktop``): JSON status + configure endpoints.
- ``setup_router`` (root ``/setup``): a self-contained HTML setup screen shown
  on first launch, before the React app, so a non-technical SME can paste their
  key or choose offline. Registered ahead of the SPA static mount so ``/setup``
  resolves.
"""

from __future__ import annotations

from fastapi import APIRouter, Body
from fastapi.responses import HTMLResponse, JSONResponse

from desktop import config_store

router = APIRouter(prefix="/api/desktop", tags=["desktop"])
setup_router = APIRouter(tags=["desktop"])


@router.get("/status")
def status() -> dict:
    return {
        "configured": config_store.is_configured(),
        "offline": config_store.is_offline(),
        "has_key": config_store.load_api_key() is not None,
    }


@router.post("/configure")
def configure(payload: dict = Body(...)) -> JSONResponse:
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
<title>Set up IRB Explorer</title>
<style>
  :root { color-scheme: light dark; }
  * { box-sizing: border-box; }
  body { font: 15px/1.5 -apple-system, "SF Pro Text", system-ui, sans-serif;
         margin: 0; min-height: 100vh; display: grid; place-items: center;
         background: #0d1117; color: #e6edf3; }
  .card { width: 560px; max-width: 92vw; background: #161b22; border: 1px solid #21262d;
          border-radius: 14px; padding: 34px 36px; box-shadow: 0 20px 60px #0007; }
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
    <div class="badge">First-run setup</div>
    <h1>Welcome to IRB Explorer</h1>
    <p class="sub">To run the full review pipeline (jurisdictional gates, triage, and §46.111
      review), paste your Anthropic API key. It's stored encrypted on this Mac and sent only over
      HTTPS — documents are de-identified before any call.</p>

    <label for="key">Anthropic API key</label>
    <input id="key" type="password" placeholder="sk-ant-…" autocomplete="off" spellcheck="false">
    <div class="err" id="err"></div>
    <button class="btn" id="save">Save &amp; continue</button>

    <div class="alt"><a id="offline">Skip — run offline (de-identification only)</a></div>

    <div class="note">You can change this later in <b>Admin → LLM</b>. Each analyst uses their own
      key. No key is bundled in the app.</div>
  </div>
<script>
  const err = document.getElementById('err');
  async function configure(body){
    err.textContent = '';
    const r = await fetch('/api/desktop/configure', {method:'POST',
      headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
    const j = await r.json().catch(()=>({}));
    if (r.ok && j.ok) { window.location.href = '/'; }
    else { err.textContent = j.error || 'Something went wrong.'; save.disabled = false; }
  }
  const save = document.getElementById('save');
  save.onclick = () => {
    const key = document.getElementById('key').value.trim();
    if (!key) { err.textContent = 'Please paste your API key, or choose offline.'; return; }
    save.disabled = true; configure({mode:'key', api_key:key});
  };
  document.getElementById('key').addEventListener('keydown', e => { if(e.key==='Enter') save.click(); });
  document.getElementById('offline').onclick = () => configure({mode:'offline'});
</script>
</body></html>"""


@setup_router.get("/setup", response_class=HTMLResponse, include_in_schema=False)
def setup_page() -> HTMLResponse:
    return HTMLResponse(_SETUP_HTML)
