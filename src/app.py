import logging

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from api.admin import any_admin_router as admin_any_admin_router
from api.admin import router as admin_router
from api.auth import router as auth_router
from api.body_limit import BodySizeLimitMiddleware
from api.desktop import router as desktop_router
from api.desktop import setup_router
from api.docs import router as docs_router
from api.health import router as health_router
from api.modules import router as modules_router
from api.onboarding import router as onboarding_router
from api.security import SecurityMiddleware
from config import get_settings
from resources import resource_root
from web.routes import router as web_router

REPO_ROOT = resource_root()

log = logging.getLogger(__name__)

WEB_DIR = REPO_ROOT / "src" / "web"
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"


class SPAStaticFiles(StaticFiles):
    """Serve the built SPA, falling back to ``index.html`` for client-side routes.

    Plain ``StaticFiles`` 404s any path that isn't a real file, so a browser
    reload or bookmark on a React-Router route (``/admin``, ``/studies/:id``,
    ``/admin/brand``) returned a JSON 404 instead of the app. This returns
    ``index.html`` for such paths so the router can resolve them in the browser.

    The fallback is deliberately narrow: it does NOT apply to ``/api/*`` (API
    404s must stay JSON) or to asset-looking paths (a segment containing a dot),
    so a genuinely missing ``*.js``/``*.png`` still 404s instead of silently
    returning HTML.
    """

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404:
                raise
            last = path.rsplit("/", 1)[-1]
            if path.startswith("api/") or path.startswith("static/") or "." in last:
                raise
            return await super().get_response("index.html", scope)


def _mock_idp_is_the_provider() -> bool:
    """Whether to mount the mock IdP at all.

    Asks ``active_provider()`` rather than reading the setting itself, so the
    router that gets mounted and the provider that gets used cannot disagree —
    including about ``MOCK_IDP_ENABLED``, the env opt-in that keeps an
    unconfigured install off the mock path entirely.

    That read needs the encryption key and a migrated database, neither
    guaranteed at import time (``uvicorn app:app`` before ``make db-upgrade``,
    a container starting ahead of its migration job), so an unanswerable
    question is answered "no": a mock IdP that fails to appear is a demo that
    needs a restart, while one that appears by accident is a way in.
    """
    try:
        from auth.providers import active_provider

        return active_provider().name == "mock"
    except Exception:  # noqa: BLE001 — see docstring; never mount on doubt
        log.warning("could not read the auth provider; mock IdP not mounted")
        return False


def _mount_active_modules(app: FastAPI) -> None:
    """Mount the routers of every module that is both present and switched on.

    This loop is what makes `module_entitlements` a real switch rather than a
    boolean nobody reads. Before it, `app.py` mounted IRB Review's seven
    routers plus its admin router unconditionally, so a disabled module still
    served every one of its endpoints.

    **`active()`, never `discover()`.** The conjunction — code present AND
    entitled — is the product decision; mounting what is merely present would
    serve a module nobody bought.

    **A disabled module 404s, and that is the point.** Nothing is mounted, so
    there is no route to refuse: a 403 would tell a caller the feature exists,
    which is the fact the module system is supposed to be able to keep. See
    `modules/consent/api.py` for the same reasoning one level down, at the
    per-caller gate.

    **Called at app construction, so a change needs a new app.** Discovery
    imports code (`registry.discover`'s docstring argues why that is not a
    per-request operation), and FastAPI has no supported unmount. Enabling a
    module through the admin API therefore takes effect on the next process
    start — which is what `POST /api/admin/modules/{id}/enable` tells the
    caller in its response.

    **An unanswerable question mounts nothing**, the same posture as
    `_mock_idp_is_the_provider` above: reading entitlement needs a migrated
    database, and `app = create_app()` runs at import, ahead of the migration
    job in a container that starts in the wrong order. A module that fails to
    appear is a restart; one that appears because the switch could not be read
    is a product served unbought.
    """
    try:
        from modules.registry import active

        descriptors = active()
    except Exception:  # noqa: BLE001 — see docstring; never mount on doubt
        log.warning("could not read module entitlements; no module mounted")
        return
    for descriptor in descriptors.values():
        for router in descriptor.routers:
            app.include_router(router)


def create_app() -> FastAPI:
    settings = get_settings()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)

    # Admin-installed ML packs live outside the bundle and reach the process by
    # being inserted on sys.path. desktop/main.py did this and nothing else
    # did, so every other way of running the product — make dev, the Docker
    # image, uvicorn app:app — booted with the packs on disk and none of them
    # importable. The knowledge base is where that showed: documents ingested,
    # chunks stored, and kb.embed then raised "installed but not importable"
    # so retrieval returned nothing and no KB block was ever injected.
    #
    # Non-fatal on purpose. A pack that will not activate is a feature that is
    # absent, which every consumer already handles; it is never a reason for
    # the server not to start.
    try:
        from mlpacks.activate import activate_installed_packs

        activate_installed_packs()
    except Exception:  # noqa: BLE001 — never block startup on pack activation
        log.warning("ML pack activation failed; packs stay inactive", exc_info=True)

    app = FastAPI(title="VIA — Virtual IRB Assistant", version="0.3.0")

    # First thing on the request, before any route and before Starlette spools
    # an upload to disk. `modules/pack.py::write_capped` caps what the module
    # installer WRITES, which is a different question and cannot answer this
    # one: by the time a route body runs, the whole request has already been
    # read. See api/body_limit.py.
    app.add_middleware(BodySizeLimitMiddleware)

    # Cookie-authenticated writes are same-origin only, and every response gets
    # a restrictive browser policy. HSTS is enabled for real hosted installs,
    # never for the loopback-only desktop app or auth-disabled development.
    hsts = (
        settings.resolved_auth_mode == "oidc"
        and settings.app_hostname.strip().lower()
        not in {"", "localhost", "127.0.0.1", "::1", "[::1]"}
    )
    app.add_middleware(SecurityMiddleware, hsts=hsts)

    # Host-header poisoning can otherwise flow into redirects and absolute URL
    # construction. TestClient and loopback probes remain explicitly allowed.
    configured_host = settings.app_hostname.strip().split(":", 1)[0]
    allowed_hosts = [
        host
        for host in {configured_host, "localhost", "127.0.0.1", "[::1]", "testserver"}
        if host
    ]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)

    static_dir = WEB_DIR / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    from web.brand_routes import admin_router as brand_admin_router
    from web.brand_routes import router as brand_router

    app.include_router(web_router)
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(admin_router)
    # Same prefix again, any-module-admin gate: the Users screen, which a
    # module admin must reach to staff their own module.
    app.include_router(admin_any_admin_router)
    # Which modules this install runs, as data — the nav endpoint. Core, not a
    # module: it has to answer for a caller whose every module is switched off.
    app.include_router(modules_router)
    _mount_active_modules(app)
    app.include_router(brand_router)
    # The wizard: flag-gated then install-admin — see web/brand_routes.
    app.include_router(brand_admin_router)
    # /api/desktop/* and /setup deal in local-auth cookies + the desktop
    # config_store file; mounting them on a server/OIDC deploy would expose
    # an unauthenticated first-run-setup surface that doesn't apply there.
    if settings.resolved_auth_mode == "local":
        app.include_router(desktop_router)
        app.include_router(setup_router)
    app.include_router(onboarding_router)
    app.include_router(docs_router)
    # The mock IdP mints directory users and issues codes with no app auth in
    # front of it — which is exactly what a demo needs and exactly what a
    # customer deployment must not have. It exists only where it is the
    # configured provider.
    if _mock_idp_is_the_provider():
        from mockidp.server import router as mockidp_router

        app.include_router(mockidp_router)

    # When SERVE_FRONTEND is enabled and the production build exists, mount
    # the React app at root. In development the React app runs on Vite at
    # :5173 and proxies /api → :8000, so this branch is dormant.
    if settings.serve_frontend and FRONTEND_DIST.exists():
        app.mount(
            "/",
            SPAStaticFiles(directory=FRONTEND_DIST, html=True),
            name="frontend",
        )

    return app


app = create_app()
