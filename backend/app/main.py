from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .core.config import get_settings
from .db.database import init_db
from .db.seed import seed
from .api import public, admin
from .security.auth import client_ip, is_locked_out
from .db.database import SessionLocal
from .rag.pipeline import repair_legacy_unresolved_queries

settings = get_settings()

app = FastAPI(title="Alkhidmat Health AI Assistant", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.allowed_origins.split(",") if o.strip()] or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(public.router)
app.include_router(admin.router)

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


@app.on_event("startup")
def startup():
    init_db()
    seed()
    db = SessionLocal()
    try:
        repair_legacy_unresolved_queries(db)
    finally:
        db.close()
    from .rag.vectorstore import get_vector_store
    get_vector_store()
    # warm up embeddings + vector index in background so the first user query is fast
    import threading
    def _warm():
        try:
            from .rag.vectorstore import get_vector_store
            from .rag.embeddings import embed_texts
            vs = get_vector_store()
            embed_texts(["warmup"])
            vs.smart_search("warmup", k=1, top_n=1, use_rerank=False, expand=False)
        except Exception:
            pass
    threading.Thread(target=_warm, daemon=True).start()


def _admin_locked(ip: str) -> bool:
    db = SessionLocal()
    try:
        return is_locked_out(db, ip)
    finally:
        db.close()


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND / "index.html")


@app.get("/admin", include_in_schema=False)
def admin_page(request: Request):
    # While the client IP is locked out, silently redirect to the public chat.
    if _admin_locked(client_ip(request)):
        return RedirectResponse(url="/", status_code=302)
    return FileResponse(FRONTEND / "admin.html")


@app.get("/widget.js", include_in_schema=False)
def widget():
    return FileResponse(FRONTEND / "widget.js", media_type="application/javascript")


if FRONTEND.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND)), name="static")
