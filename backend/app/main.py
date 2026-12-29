import logging
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.gzip import GZipMiddleware

from .api import allocation, assets, assistant, auth, canals, crop, imports, kpi, land, ops, scada, water
from .config import settings
from .security import COOKIE, rate_limited, token_hash

log = logging.getLogger("idss")
app = FastAPI(title="UP Irrigation Decision Support System", version="1.0.0", docs_url=None, redoc_url=None,
              openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000)
for mod in (auth, ops, canals, water, land, crop, allocation, scada, assets, kpi, imports, assistant):
    app.include_router(mod.r, prefix="/api")


def csp() -> str:
    img = "'self' data: blob:"
    b = settings().basemap_url
    if b.startswith("https://"):
        img += " https://" + b.split("/")[2].replace("{s}", "*")
    return (f"default-src 'self'; img-src {img}; connect-src 'self' {img.split('blob:')[1]}; worker-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and "/tiles/" not in path:
        tok = request.cookies.get(COOKIE)
        key = token_hash(tok) if tok else (request.client.host if request.client else "?")
        if rate_limited(key, settings().rate_limit_per_minute):
            return JSONResponse({"detail": "Too many requests. Wait a minute."}, 429)
    try:
        resp = await call_next(request)
    except Exception:
        ref = uuid.uuid4().hex[:8]
        log.exception("unhandled error %s on %s", ref, path)
        resp = JSONResponse({"detail": f"Something went wrong. Quote reference {ref} to support."}, 500)
    h = resp.headers
    h["Content-Security-Policy"] = csp()
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "same-origin"
    h["Permissions-Policy"] = "geolocation=(self), camera=(self), microphone=()"
    if settings().cookie_secure:
        h["Strict-Transport-Security"] = "max-age=31536000"
    if path.startswith("/api/") and "cache-control" not in h:
        h["Cache-Control"] = "no-store"
    return resp


@app.get("/{path:path}", include_in_schema=False)
def frontend(path: str):
    if path.startswith("api/"):
        raise HTTPException(404)
    root = settings().frontend_dir.resolve()
    f = (root / path).resolve()
    if path and f.is_file() and f.is_relative_to(root):
        hdr = {"Cache-Control": "public, max-age=31536000, immutable"} if path.startswith("assets/") else {"Cache-Control": "no-cache"}
        mt = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".webmanifest": "application/manifest+json"}
        return FileResponse(f, headers=hdr, media_type=mt.get(f.suffix))  # Windows registry can give .js a wrong type
    if not (root / "index.html").is_file():
        raise HTTPException(503, "The web interface has not been built")
    return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})
