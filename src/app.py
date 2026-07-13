from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from api.admin import router as admin_router
from api.auth import router as auth_router
from api.determination import router as determination_router
from api.desktop import router as desktop_router
from api.desktop import setup_router
from api.docs import router as docs_router
from api.health import router as health_router
from api.jurisdictional import router as jurisdictional_router
from api.review import router as review_router
from api.studies import router as studies_router
from api.submissions import router as submissions_router
from api.triage import router as triage_router
from config import get_settings
from resources import resource_root
from web.routes import router as web_router

REPO_ROOT = resource_root()
WEB_DIR = REPO_ROOT / "src" / "web"
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"


def create_app() -> FastAPI:
    settings = get_settings()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="IRB Explorer", version="0.3.0")

    static_dir = WEB_DIR / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    from web.brand_routes import router as brand_router

    app.include_router(web_router)
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(admin_router)
    app.include_router(submissions_router)
    app.include_router(jurisdictional_router)
    app.include_router(triage_router)
    app.include_router(review_router)
    app.include_router(determination_router)
    app.include_router(studies_router)
    app.include_router(brand_router)
    # /api/desktop/* and /setup deal in local-auth cookies + the desktop
    # config_store file; mounting them on a server/OIDC deploy would expose
    # an unauthenticated first-run-setup surface that doesn't apply there.
    if settings.resolved_auth_mode == "local":
        app.include_router(desktop_router)
        app.include_router(setup_router)
    app.include_router(docs_router)

    # When SERVE_FRONTEND is enabled and the production build exists, mount
    # the React app at root. In development the React app runs on Vite at
    # :5173 and proxies /api → :8000, so this branch is dormant.
    if settings.serve_frontend and FRONTEND_DIST.exists():
        app.mount(
            "/",
            StaticFiles(directory=FRONTEND_DIST, html=True),
            name="frontend",
        )

    return app


app = create_app()
