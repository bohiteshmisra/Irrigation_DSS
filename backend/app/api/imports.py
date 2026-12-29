from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile

from ..config import settings
from ..importing import ADMIN_ONLY, KINDS, commit, read_table, stage
from ..models import ImportBatch
from .common import Ctx, Depends, Session, audit, fetch, get_db, need, page, row, scoped, select

r = APIRouter(prefix="/imports", tags=["imports"])


@r.get("/kinds")
def kinds(c: Ctx = Depends(need("import"))):
    return [{"kind": k, "map": v[4], "columns": [{"name": n, "required": bool(q)} for n, (_, q) in v[3].items()]}
            for k, v in KINDS.items() if "admin" in c.perms or k not in ADMIN_ONLY]


@r.get("/template/{kind}.csv")
def template(kind: str, c: Ctx = Depends(need("import"))):
    if kind not in KINDS:
        raise HTTPException(404)
    cols = list(KINDS[kind][3]) + (["wkt"] if KINDS[kind][4] else [])
    return Response("\ufeff" + ",".join(cols) + "\r\n", media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{kind}_template.csv"'})


def _read(f: UploadFile) -> bytes:
    limit = settings().max_upload_mb * 1024 * 1024
    data = f.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File is larger than {settings().max_upload_mb} MB")
    return data


@r.post("/{kind}")
def upload(kind: str, file: UploadFile = File(), attributes: UploadFile | None = File(None), epsg: int | None = Form(None),
           legacy_font: bool = Form(False), c: Ctx = Depends(need("import")), db: Session = Depends(get_db)):
    if kind not in KINDS:
        raise HTTPException(404)
    if kind in ADMIN_ONLY and "admin" not in c.perms:
        raise HTTPException(403, "Only an administrator can import this")
    try:
        attrs = read_table(attributes.filename or "", _read(attributes)) if attributes else None
        b = stage(db, kind, file.filename or "", _read(file), c.user.username, c.user.unit_id, c.unit_path, epsg, legacy_font, attrs)
    except ValueError as e:
        raise HTTPException(422, str(e))
    audit(db, c.user.username, "import_validated", kind, batch=b.id, file=b.file_name, sha256=b.file_sha256, errors=len(b.errors))
    db.commit()
    return {**row(b, "rows"), "row_count": len(b.rows)}


@r.post("/batches/{id_}/commit")
def commit_batch(id_: int, c: Ctx = Depends(need("import")), db: Session = Depends(get_db)):
    b = fetch(db, ImportBatch, id_, c)
    if b.kind in ADMIN_ONLY and "admin" not in c.perms:
        raise HTTPException(403, "Only an administrator can import this")
    if b.status != "validated":
        raise HTTPException(409, f"This import is {b.status}")
    res = commit(db, b)
    b.status, b.rows = "committed", []  # staged copies may hold personal data, so they are cleared
    audit(db, c.user.username, "import_committed", b.kind, batch=b.id, result=res)
    db.commit()
    return res


@r.get("/batches")
def batches(c: Ctx = Depends(need("import")), db: Session = Depends(get_db)):
    _, rows = page(db, scoped(select(ImportBatch), ImportBatch, c).order_by(ImportBatch.id.desc()), 30, 0)
    return [row(b, "rows") for b in rows]
