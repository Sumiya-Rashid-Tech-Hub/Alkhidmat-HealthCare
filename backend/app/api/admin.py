import io
import json
import re
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..db.database import get_db, SessionLocal
from ..db import models
from ..security.auth import (get_admin, client_ip, verify_password, new_session,
                             record_attempt, is_locked_out, is_trusted_ip,
                             revoke_jti)
from ..rag.vectorstore import get_vector_store
from ..rag import faqs
from ..agents import supervisor

settings = get_settings()
router = APIRouter(prefix="/api/admin", tags=["admin"])


def _audit(db: Session, action: str, summary: str, actor: str = "admin"):
    last = db.query(models.AuditLog).order_by(models.AuditLog.log_no.desc()).first()
    log_no = (last.log_no + 1) if last and last.log_no else 1
    db.add(models.AuditLog(log_no=log_no, actor=actor, action_type=action, summary=summary))
    db.commit()
    return log_no


# ---------------- Auth ----------------

class LoginRequest(BaseModel):
    password: str


@router.post("/login")
def login(req: LoginRequest, request: Request, db: Session = Depends(get_db)):
    ip = client_ip(request)
    ua = request.headers.get("user-agent", "")
    if is_locked_out(db, ip):
        # silent: pretend success-ish but issue no token; frontend redirects to public chat
        raise HTTPException(status_code=423, detail="locked")
    if not settings.admin_password_hash:
        raise HTTPException(
            status_code=503,
            detail="Admin login is not configured. Set ADMIN_PASSWORD_HASH in the deployment environment.",
        )
    ok = bool(req.password and settings.admin_password_hash
              and verify_password(req.password, settings.admin_password_hash))
    record_attempt(db, ip, ok, ua)
    if not ok:
        raise HTTPException(status_code=401, detail="invalid credentials")

    token, jti = new_session(db, request)
    # unrecognized IP alert
    if not is_trusted_ip(db, ip):
        db.add(models.AdminNotification(kind="unrecognized_ip", ip_address=ip,
                                        detail=ua[:256], jti=jti))
        db.commit()
        _audit(db, "security_alert", f"Login from unrecognized IP {ip}", actor="system")
    _audit(db, "login", f"Admin login from {ip}")
    return {"token": token, "jti": jti}


@router.post("/logout")
def logout(request: Request, admin=Depends(get_admin), db: Session = Depends(get_db)):
    revoke_jti(db, admin["jti"])
    return {"ok": True}


@router.get("/me")
def me(admin=Depends(get_admin)):
    return {"user": admin.get("sub"), "jti": admin.get("jti")}


# ---------------- Security: lockout / trusted IPs / sessions ----------------

@router.get("/security/lockouts")
def lockouts(db: Session = Depends(get_db), admin=Depends(get_admin)):
    cutoff = datetime.utcnow() - timedelta(minutes=settings.lockout_window_minutes)
    rows = (db.query(models.LoginAttempt.ip_address,
                     func.count(models.LoginAttempt.id).label("fails"),
                     func.max(models.LoginAttempt.timestamp).label("last"))
            .filter(models.LoginAttempt.success.is_(False),
                    models.LoginAttempt.timestamp >= cutoff)
            .group_by(models.LoginAttempt.ip_address)
            .having(func.count(models.LoginAttempt.id) >= settings.lockout_max_attempts)
            .all())
    return {"locked_ips": [{"ip": r.ip_address, "fails": r.fails,
                            "last": r.last.isoformat() if r.last else None} for r in rows]}


class IpRequest(BaseModel):
    ip: str


@router.post("/security/unblock")
def unblock(req: IpRequest, db: Session = Depends(get_db), admin=Depends(get_admin)):
    cutoff = datetime.utcnow() - timedelta(minutes=settings.lockout_window_minutes * 4)
    db.query(models.LoginAttempt).filter(
        models.LoginAttempt.ip_address == req.ip,
        models.LoginAttempt.timestamp >= cutoff).delete(synchronize_session=False)
    db.commit()
    _audit(db, "security", f"Unblocked IP {req.ip}")
    return {"ok": True}


@router.get("/security/trusted-ips")
def trusted_ips(db: Session = Depends(get_db), admin=Depends(get_admin)):
    rows = db.query(models.TrustedIP).order_by(models.TrustedIP.id.desc()).all()
    return {"trusted": [{"ip": t.ip_address, "added": t.added_at.isoformat() if t.added_at else None,
                         "note": t.note} for t in rows]}


@router.post("/security/trust-ip")
def trust_ip(req: IpRequest, db: Session = Depends(get_db), admin=Depends(get_admin)):
    if not db.query(models.TrustedIP).filter_by(ip_address=req.ip).first():
        db.add(models.TrustedIP(ip_address=req.ip, note="trusted via admin panel"))
        db.commit()
    _audit(db, "security", f"Trusted IP {req.ip}")
    return {"ok": True}


class ChangePasswordRequest(BaseModel):
    new_password: str


@router.post("/security/change-password")
def change_password(req: ChangePasswordRequest, db: Session = Depends(get_db), admin=Depends(get_admin)):
    from passlib.hash import bcrypt
    if len(req.new_password) < 8:
        raise HTTPException(400, "password must be at least 8 characters")
    hash_ = bcrypt.hash(req.new_password)
    # persist to .env (cached settings will reload on next login)
    env_path = Path.cwd() / ".env"
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
        updated = []
        for line in lines:
            if line.startswith("ADMIN_PASSWORD_HASH="):
                updated.append(f"ADMIN_PASSWORD_HASH={hash_}")
            else:
                updated.append(line)
        env_path.write_text("\n".join(updated), encoding="utf-8")
    # force settings reload so the new password works immediately (no restart)
    from ..core.config import get_settings
    get_settings.cache_clear()
    _audit(db, "security", "Admin changed password")
    return {"ok": True}


@router.post("/security/revoke-session")
def revoke_session(jti: str, db: Session = Depends(get_db), admin=Depends(get_admin)):
    revoke_jti(db, jti)
    _audit(db, "security", f"Revoked session {jti[:8]}…")
    return {"ok": True}


@router.get("/notifications")
def notifications(db: Session = Depends(get_db), admin=Depends(get_admin)):
    rows = (db.query(models.AdminNotification)
            .filter(models.AdminNotification.acknowledged.is_(False))
            .order_by(models.AdminNotification.id.desc()).limit(20).all())
    return {"notifications": [{
        "id": n.id, "kind": n.kind, "ip": n.ip_address, "detail": n.detail,
        "jti": n.jti, "created_at": n.created_at.isoformat() if n.created_at else None,
    } for n in rows]}


@router.post("/notifications/{nid}/ack")
def ack_notification(nid: int, db: Session = Depends(get_db), admin=Depends(get_admin)):
    n = db.query(models.AdminNotification).get(nid)
    if n:
        n.acknowledged = True
        db.commit()
    return {"ok": True}


# ---------------- Analytics dashboard ----------------

@router.get("/overview")
def overview(db: Session = Depends(get_db), admin=Depends(get_admin)):
    total = db.query(models.QueryLog).count()
    answered = db.query(models.QueryLog).filter(models.QueryLog.resolved.is_(True)).count()
    unanswered = db.query(models.UnresolvedQuery).filter(models.UnresolvedQuery.status == "open").count()
    faq_hits = db.query(models.QueryLog).filter(models.QueryLog.faq_hit.is_(True)).count()
    injections = db.query(models.InjectionLog).count()
    avg_lat = db.query(func.avg(models.QueryLog.latency_ms)).scalar() or 0
    # RAG eval metrics (stored per query as json-ish string)
    faith, rel, gnd, n = 0.0, 0.0, 0.0, 0
    for q in db.query(models.QueryLog).filter(models.QueryLog.rag_scores.isnot(None)).limit(500):
        try:
            s = eval(q.rag_scores) if isinstance(q.rag_scores, str) else q.rag_scores
            faith += s.get("faithfulness", 0); rel += s.get("answer_relevance", 0)
            gnd += s.get("groundedness", 0); n += 1
        except Exception:
            pass
    return {
        "total_queries": total,
        "answered": answered,
        "unanswered_open": unanswered,
        "faq_hit_rate": round(faq_hits / total, 3) if total else 0.0,
        "injection_attempts": injections,
        "avg_latency_ms": round(float(avg_lat), 1),
        "rag_metrics": {
            "faithfulness": round(faith / n, 3) if n else None,
            "answer_relevance": round(rel / n, 3) if n else None,
            "groundedness": round(gnd / n, 3) if n else None,
            "sample_size": n,
        },
    }


@router.get("/queries")
def recent_queries(limit: int = 50, db: Session = Depends(get_db), admin=Depends(get_admin)):
    rows = (db.query(models.QueryLog).order_by(models.QueryLog.id.desc())
            .limit(limit).all())
    return {"queries": [{
        "id": q.id, "ts": q.timestamp.isoformat() if q.timestamp else None,
        "question": q.question, "answer": (q.answer or "")[:300],
        "sources": (q.source_files or "").split(",") if q.source_files else [],
        "faq_hit": q.faq_hit, "injection": q.injection_blocked,
        "latency_ms": q.latency_ms, "mode": q.mode, "resolved": q.resolved,
    } for q in rows]}


@router.get("/analytics/timeseries")
def analytics_timeseries(days: int = 14, db: Session = Depends(get_db), admin=Depends(get_admin)):
    """Daily buckets for dashboard charts."""
    days = max(1, min(days, 90))
    since = datetime.utcnow() - timedelta(days=days)
    rows = (db.query(models.QueryLog)
            .filter(models.QueryLog.timestamp >= since).all())
    inj = (db.query(models.InjectionLog)
           .filter(models.InjectionLog.timestamp >= since).count())
    unres = (db.query(models.UnresolvedQuery)
             .filter(models.UnresolvedQuery.timestamp >= since).count())

    buckets = {}
    for i in range(days):
        d = (since + timedelta(days=i)).date().isoformat()
        buckets[d] = {"date": d, "queries": 0, "faq": 0, "llm": 0,
                      "injections": 0, "unresolved": 0, "latency_sum": 0.0}
    for q in rows:
        d = q.timestamp.date().isoformat() if q.timestamp else None
        if d not in buckets:
            continue
        b = buckets[d]
        b["queries"] += 1
        b["latency_sum"] += q.latency_ms or 0
        if q.injection_blocked:
            b["injections"] += 1
        elif q.faq_hit:
            b["faq"] += 1
        else:
            b["llm"] += 1
        if not q.resolved:
            b["unresolved"] += 1
    data = [buckets[k] for k in sorted(buckets)]
    for b in data:
        b["avg_latency"] = round(b.pop("latency_sum") / b["queries"], 1) if b["queries"] else 0
    return {"days": data, "totals": {
        "queries": len(rows), "injections": inj, "unresolved": unres,
    }}


# ---------------- Unresolved queries ----------------

@router.get("/unresolved")
def unresolved(db: Session = Depends(get_db), admin=Depends(get_admin)):
    rows = (db.query(models.UnresolvedQuery)
            .filter(models.UnresolvedQuery.status == "open")
            .order_by(models.UnresolvedQuery.id.desc()).all())
    return {"unresolved": [{
        "id": u.id, "question": u.question,
        "ts": u.timestamp.isoformat() if u.timestamp else None,
    } for u in rows]}


class AnswerRequest(BaseModel):
    kb_file: str
    answer: str


@router.post("/unresolved/{uid}/answer")
def add_answer(uid: int, req: AnswerRequest, db: Session = Depends(get_db),
               admin=Depends(get_admin)):
    u = db.query(models.UnresolvedQuery).get(uid)
    if not u:
        raise HTTPException(404, "not found")
    kb_file = Path(settings.kb_path) / req.kb_file
    if not re.match(r"^[\w\-]+\.md$", req.kb_file):
        raise HTTPException(400, "invalid filename")
    entry = f"\n\n## Q: {u.question}\nA: {req.answer}\n"
    if kb_file.exists():
        kb_file.open("a", encoding="utf-8").write(entry)
    else:
        kb_file.write_text(f"# {req.kb_file}\n{entry}", encoding="utf-8")
    try:
        get_vector_store().add_texts([(f"Q: {u.question}\nA: {req.answer}", req.kb_file)])
    except Exception:
        pass
    try:
        faqs.append(u.question, req.answer, source=req.kb_file, status="manual")
    except Exception:
        pass
    u.status = "resolved"
    u.resolved_at = datetime.utcnow()
    u.kb_file = req.kb_file
    db.commit()
    _audit(db, "kb_update", f"Answered unresolved query #{uid} into {req.kb_file}")
    return {"ok": True}


@router.post("/unresolved/{uid}/resolve")
def mark_resolved(uid: int, db: Session = Depends(get_db), admin=Depends(get_admin)):
    u = db.query(models.UnresolvedQuery).get(uid)
    if u:
        u.status = "resolved"
        u.resolved_at = datetime.utcnow()
        db.commit()
        _audit(db, "query", f"Marked unresolved query #{uid} resolved")
    return {"ok": True}


@router.get("/unresolved/resolved")
def resolved_queries(db: Session = Depends(get_db), admin=Depends(get_admin)):
    rows = (db.query(models.UnresolvedQuery)
            .filter(models.UnresolvedQuery.status == "resolved")
            .order_by(models.UnresolvedQuery.resolved_at.desc().nullslast()).limit(200).all())
    return {"resolved": [{
        "id": u.id, "question": u.question,
        "ts": u.timestamp.isoformat() if u.timestamp else None,
        "resolved_at": u.resolved_at.isoformat() if u.resolved_at else None,
        "kb_file": u.kb_file,
    } for u in rows]}


# ---------------- Injection log ----------------

@router.get("/injections")
def injections(db: Session = Depends(get_db), admin=Depends(get_admin)):
    rows = (db.query(models.InjectionLog).order_by(models.InjectionLog.id.desc())
            .limit(200).all())
    return {"injections": [{
        "id": i.id, "query": i.query, "refusal": i.refusal,
        "ip": i.ip_address,
        "ts": i.timestamp.isoformat() if i.timestamp else None,
    } for i in rows]}


# ---------------- KB file manager ----------------

@router.get("/kb/files")
def kb_files(admin=Depends(get_admin)):
    out = []
    for f in sorted(settings.kb_path.glob("*.md")):
        out.append({"name": f.name, "size": f.stat().st_size,
                    "updated": datetime.fromtimestamp(f.stat().st_mtime).isoformat()})
    return {"files": out}


class FileUpdate(BaseModel):
    content: str


@router.put("/kb/files/{name}")
def update_kb_file(name: str, req: FileUpdate, db: Session = Depends(get_db),
                  admin=Depends(get_admin)):
    if not re.match(r"^[\w\-]+\.md$", name):
        raise HTTPException(400, "invalid filename")
    path = settings.kb_path / name
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(req.content, encoding="utf-8")
    # rebuild index for this file: simplest reliable path is full rebuild in background-ish
    try:
        get_vector_store().build()
    except Exception:
        pass
    _audit(db, "kb_update", f"Updated KB file {name} ({len(old)} -> {len(req.content)} chars)")
    return {"ok": True}


@router.post("/kb/upload")
async def upload_kb(file: UploadFile = File(...), admin=Depends(get_admin),
                    db: Session = Depends(get_db)):
    name = Path(file.filename or "upload.md").name
    if not name.endswith(".md"):
        raise HTTPException(400, "only .md files allowed")
    content = (await file.read()).decode("utf-8", errors="replace")
    (settings.kb_path / name).write_text(content, encoding="utf-8")
    try:
        get_vector_store().build()
    except Exception:
        pass
    _audit(db, "kb_upload", f"Uploaded KB file {name}")
    return {"ok": True, "name": name}


@router.delete("/kb/files/{name}")
def delete_kb_file(name: str, db: Session = Depends(get_db), admin=Depends(get_admin)):
    if not re.match(r"^[\w\-]+\.md$", name):
        raise HTTPException(400, "invalid filename")
    p = settings.kb_path / name
    if not p.exists():
        raise HTTPException(404, "file not found")
    p.unlink()
    try:
        get_vector_store().build()
    except Exception:
        pass
    _audit(db, "kb_delete", f"Deleted KB file {name}")
    return {"ok": True}


@router.post("/kb/rebuild")
def rebuild_index(db: Session = Depends(get_db), admin=Depends(get_admin)):
    n = get_vector_store().build()
    _audit(db, "kb_rebuild", f"Rebuilt vector index ({n} chunks)")
    return {"ok": True, "chunks": n}


@router.get("/kb/files/{name}/content")
def kb_file_content(name: str, admin=Depends(get_admin)):
    if not re.match(r"^[\w\-]+\.md$", name):
        raise HTTPException(400, "invalid filename")
    path = settings.kb_path / name
    if not path.exists():
        raise HTTPException(404, "not found")
    return {"name": name, "content": path.read_text(encoding="utf-8")}


# ---------------- Audit history (read-only) ----------------

@router.get("/audit")
def audit_logs(limit: int = 200, db: Session = Depends(get_db), admin=Depends(get_admin)):
    rows = (db.query(models.AuditLog).order_by(models.AuditLog.log_no.desc())
            .limit(limit).all())
    return {"logs": [{
        "log_no": l.log_no, "ts": l.timestamp.isoformat() if l.timestamp else None,
        "actor": l.actor, "action": l.action_type, "summary": l.summary,
        "continue_active": l.continue_active,
    } for l in rows]}


@router.post("/audit/{log_no}/continue")
def continue_job(log_no: int, db: Session = Depends(get_db), admin=Depends(get_admin)):
    """Re-trigger approval interrupt for a paused agent job (button moves to newest log)."""
    log = db.query(models.AuditLog).filter_by(log_no=log_no).first()
    if not log or not log.staging_ref or log.action_type != "agent_paused":
        raise HTTPException(404, "no paused job on this log")
    # deactivate this log's button; newest paused log for job gets it
    job = db.query(models.AgentJob).filter_by(id=log.staging_ref).first()
    if not job or job.status != "paused":
        raise HTTPException(409, "job not in paused state")
    log.continue_active = False
    # find newest paused log for same job and activate it
    newest = (db.query(models.AuditLog)
              .filter(models.AuditLog.staging_ref == log.staging_ref,
                      models.AuditLog.action_type == "agent_paused")
              .order_by(models.AuditLog.log_no.desc()).first())
    if newest:
        newest.continue_active = True
    db.commit()
    # re-run graph; it will pause again at the approval interrupt — persist fresh staging
    config = {"configurable": {"thread_id": job.id}}
    try:
        out = supervisor.graph.invoke({"job_id": job.id}, config)
        if isinstance(out, dict) and "__interrupt__" in out:
            job.status = "pending_approval"
            job.diff_payload = json.dumps(out.get("staging") or [])
            db.commit()
    except Exception:
        pass
    _audit(db, "agent_resume", f"Re-triggered approval for job {job.id[:8]}", actor="admin")
    return {"ok": True, "job_id": job.id}


# ---------------- Backup ----------------

@router.get("/backup")
def backup(admin=Depends(get_admin), db: Session = Depends(get_db)):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        # knowledge base markdown + scraped structured JSON
        for f in settings.kb_path.glob("*"):
            if f.is_file():
                z.write(f, f"kb/{f.name}")
        scraped_dir = settings.data_path / "scraped"
        if scraped_dir.exists():
            for f in scraped_dir.glob("*.json"):
                z.write(f, f"scraped/{f.name}")
        # core data files
        for extra, arc in [(settings.faq_file, "faqs.csv"), (settings.centers_file, "centers.json"),
                           (GATHER_LINKS_FILE, "gather_urls.json")]:
            p = Path(extra)
            if p.exists():
                z.write(p, arc)
        # source URLs used for the KB
        from ..scraper.site_scraper import SEED_URLS
        z.writestr("source_urls.txt", "\n".join(SEED_URLS + _load_gather_links()) + "\n")
        # full analytics / evaluation export
        analytics = {
            "generated_at": datetime.utcnow().isoformat(),
            "overview": overview(db=db, admin=admin),
            "recent_queries": [{
                "ts": q.timestamp.isoformat() if q.timestamp else None,
                "question": q.question, "answer": q.answer,
                "sources": q.source_files, "faq_hit": q.faq_hit,
                "injection": q.injection_blocked, "latency_ms": q.latency_ms,
                "resolved": q.resolved, "rag_scores": q.rag_scores,
            } for q in db.query(models.QueryLog).order_by(models.QueryLog.id.desc()).limit(1000)],
            "injections": [{
                "ts": i.timestamp.isoformat() if i.timestamp else None,
                "query": i.query, "refusal": i.refusal, "ip": i.ip_address,
            } for i in db.query(models.InjectionLog).order_by(models.InjectionLog.id.desc()).limit(500)],
            "audit_logs": [{
                "log_no": l.log_no, "ts": l.timestamp.isoformat() if l.timestamp else None,
                "actor": l.actor, "action": l.action_type, "summary": l.summary,
            } for l in db.query(models.AuditLog).order_by(models.AuditLog.log_no.desc()).limit(1000)],
            "agent_jobs": [{
                "id": j.id, "status": j.status, "urls": json.loads(j.urls or "[]"),
                "stop_reason": j.stop_reason,
                "created_at": j.created_at.isoformat() if j.created_at else None,
            } for j in db.query(models.AgentJob).order_by(models.AgentJob.created_at.desc()).limit(200)],
        }
        z.writestr("analytics.json", json.dumps(analytics, indent=2, ensure_ascii=False))
        db_path = Path(settings.database_url.replace("sqlite:///", ""))
        if db_path.exists():
            z.write(db_path, "alkhidmat.db")
    _audit(db, "backup", "Downloaded full system backup (.zip)")
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": "attachment; filename=alkhidmat-backup.zip"})


# ---------------- Agentic data gathering (LangGraph) ----------------

GATHER_LINKS_FILE = Path(settings.data_path) / "gather_urls.json"


def _load_gather_links() -> list[str]:
    try:
        return json.loads(GATHER_LINKS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_gather_links(urls: list[str]):
    GATHER_LINKS_FILE.parent.mkdir(parents=True, exist_ok=True)
    GATHER_LINKS_FILE.write_text(json.dumps(urls, indent=2), encoding="utf-8")


@router.get("/gather-links")
def gather_links(admin=Depends(get_admin)):
    from ..scraper.site_scraper import SEED_URLS
    return {"defaults": SEED_URLS, "custom": _load_gather_links()}


class LinkRequest(BaseModel):
    url: str


@router.post("/gather-links")
def add_gather_link(req: LinkRequest, db: Session = Depends(get_db), admin=Depends(get_admin)):
    url = req.url.strip()
    if not url.startswith("http"):
        raise HTTPException(400, "invalid url")
    links = _load_gather_links()
    from ..scraper.site_scraper import SEED_URLS
    if url in links or url in SEED_URLS:
        return {"ok": True, "duplicate": True}
    links.append(url)
    _save_gather_links(links)
    _audit(db, "gather_link", f"Added gather link {url}")
    return {"ok": True}


class LinkUpdateRequest(BaseModel):
    old_url: str
    new_url: str


@router.put("/gather-links")
def update_gather_link(req: LinkUpdateRequest, db: Session = Depends(get_db), admin=Depends(get_admin)):
    new_url = req.new_url.strip()
    if not new_url.startswith("http"):
        raise HTTPException(400, "invalid url")
    links = _load_gather_links()
    if req.old_url not in links:
        raise HTTPException(404, "custom link not found (seed links cannot be edited)")
    links[links.index(req.old_url)] = new_url
    _save_gather_links(links)
    _audit(db, "gather_link", f"Updated gather link {req.old_url} -> {new_url}")
    return {"ok": True}


class LinkDeleteRequest(BaseModel):
    url: str


@router.delete("/gather-links")
def delete_gather_link(req: LinkDeleteRequest, db: Session = Depends(get_db), admin=Depends(get_admin)):
    links = _load_gather_links()
    if req.url not in links:
        raise HTTPException(404, "custom link not found (seed links cannot be removed)")
    links.remove(req.url)
    _save_gather_links(links)
    _audit(db, "gather_link", f"Deleted gather link {req.url}")
    return {"ok": True}


class GatherRequest(BaseModel):
    urls: list[str] | None = None


def _run_gather(job_id: str, urls: list[str]):
    """Background worker: run the LangGraph workflow off the request thread."""
    db = SessionLocal()
    try:
        supervisor.start_gather(job_id, urls)
    except Exception as e:
        job = db.query(models.AgentJob).filter_by(id=job_id).first()
        if job:
            job.status = "error"
            job.stop_reason = str(e)[:300]
            db.commit()
    finally:
        db.close()


@router.post("/agent/gather")
def gather(req: GatherRequest, db: Session = Depends(get_db), admin=Depends(get_admin)):
    import uuid
    import threading
    job_id = uuid.uuid4().hex
    if req.urls:
        urls = [u.strip() for u in req.urls if u.strip().startswith("http")]
    else:
        from ..scraper.site_scraper import SEED_URLS
        urls = list(dict.fromkeys(SEED_URLS + _load_gather_links()))
    if not urls:
        raise HTTPException(400, "no valid urls")
    job = models.AgentJob(id=job_id, urls=json.dumps(urls), status="running")
    db.add(job)
    db.commit()
    _audit(db, "agent_start", f"Data gathering started for {len(urls)} URL(s)", actor="admin")
    threading.Thread(target=_run_gather, args=(job_id, urls), daemon=True).start()
    return {"job_id": job_id, "status": "running"}


@router.get("/agent/jobs/{job_id}")
def agent_job_detail(job_id: str, db: Session = Depends(get_db), admin=Depends(get_admin)):
    job = db.query(models.AgentJob).filter_by(id=job_id).first()
    if not job:
        raise HTTPException(404, "job not found")
    events = (db.query(models.AgentEvent).filter_by(job_id=job_id)
              .order_by(models.AgentEvent.id.asc()).all())
    return {
        "id": job.id, "status": job.status, "urls": json.loads(job.urls or "[]"),
        "stop_reason": job.stop_reason,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "staging": json.loads(job.diff_payload) if job.diff_payload else None,
        "events": [{"agent": e.agent, "message": e.message, "kind": e.kind,
                    "ts": e.timestamp.isoformat() if e.timestamp else None} for e in events],
    }


class DecisionRequest(BaseModel):
    approved: bool
    reason: str = ""


@router.post("/agent/jobs/{job_id}/decision")
def job_decision(job_id: str, req: DecisionRequest, db: Session = Depends(get_db),
                 admin=Depends(get_admin)):
    job = db.query(models.AgentJob).filter_by(id=job_id).first()
    if not job:
        raise HTTPException(404, "job not found")
    out = supervisor.apply_decision(job_id, req.approved, req.reason)
    if "error" in out:
        raise HTTPException(404, out["error"])
    return out


@router.get("/agent/jobs")
def agent_jobs(db: Session = Depends(get_db), admin=Depends(get_admin)):
    rows = db.query(models.AgentJob).order_by(models.AgentJob.created_at.desc()).limit(20).all()
    return {"jobs": [{
        "id": j.id, "status": j.status, "urls": json.loads(j.urls or "[]"),
        "stop_reason": j.stop_reason,
        "created_at": j.created_at.isoformat() if j.created_at else None,
        "staging": json.loads(j.diff_payload) if j.diff_payload else None,
    } for j in rows]}


# ---------------- Admin Ask AI ----------------

class AskRequest(BaseModel):
    message: str
    file_content: str | None = None
    file_name: str | None = None


@router.post("/ask")
def ask_ai(req: AskRequest, db: Session = Depends(get_db), admin=Depends(get_admin)):
    """Plain-language admin assistant over logs/KB/actions. Concise responses."""
    msg = req.message.lower()

    # attach-file intent: save provided content as KB file
    if req.file_content and req.file_name:
        name = Path(req.file_name).name
        if name.endswith(".md"):
            (settings.kb_path / name).write_text(req.file_content, encoding="utf-8")
            try:
                get_vector_store().build()
            except Exception:
                pass
            _audit(db, "kb_upload", f"Ask-AI uploaded {name}")
            return {"answer": f"Saved '{name}' to the knowledge base and rebuilt the index."}

    if re.search(r"(rebuild|refresh).*(index|vector)", msg):
        n = get_vector_store().build()
        _audit(db, "kb_rebuild", f"Ask-AI rebuilt index ({n} chunks)")
        return {"answer": f"Vector index rebuilt: {n} chunks indexed."}

    if re.search(r"gather|scrape|crawl|fetch.*(url|data|site)", msg):
        urls = re.findall(r"https?://[^\s,)]+", req.message)
        if urls:
            import threading, uuid as _uuid
            job_id = _uuid.uuid4().hex
            db.add(models.AgentJob(id=job_id, urls=json.dumps(urls), status="running"))
            db.commit()
            _audit(db, "agent_start", f"Ask-AI started gathering for {len(urls)} URL(s)", actor="admin")
            threading.Thread(target=_run_gather, args=(job_id, urls), daemon=True).start()
            return {"answer": f"Started data gathering for {len(urls)} URL(s). Watch the agent progress popup for live steps.",
                    "job_id": job_id}
        return {"answer": "Tell me which URLs to gather, e.g. 'gather https://example.com/page'."}

    # log lookup intents
    m = re.search(r"log\s*#?\s*(\d+)", msg)
    if m or "why did" in msg or "what was updated" in msg or "fail" in msg:
        if m:
            log = db.query(models.AuditLog).filter_by(log_no=int(m.group(1))).first()
            if log:
                return {"answer": f"Log #{log.log_no} — {log.action_type} by {log.actor} at "
                                  f"{log.timestamp}: {log.summary}"}
            return {"answer": f"No log found with number {m.group(1)}."}
        if "updated today" in msg or "what was updated" in msg:
            today = datetime.utcnow().date()
            rows = db.query(models.AuditLog).filter(
                func.date(models.AuditLog.timestamp) == today).all()
            if not rows:
                return {"answer": "No changes were logged today."}
            lines = [f"- #{r.log_no} {r.action_type}: {r.summary}" for r in rows[:10]]
            return {"answer": f"{len(rows)} change(s) today:\n" + "\n".join(lines)}
        if "fail" in msg:
            rows = (db.query(models.AgentJob)
                    .filter(models.AgentJob.status.in_(["paused", "error"])).all())
            if not rows:
                return {"answer": "No failed or paused agent jobs."}
            return {"answer": "Recent paused/failed jobs: " + "; ".join(
                f"{j.id[:8]} ({j.status}: {j.stop_reason or 'no reason'})" for j in rows[:5])}

    # generic: summarize recent activity
    _audit(db, "ask_ai", f"Ask-AI query: {req.message[:100]}")
    recent = (db.query(models.AuditLog).order_by(models.AuditLog.log_no.desc()).limit(5).all())
    overview = {
        "open_unresolved": db.query(models.UnresolvedQuery).filter_by(status="open").count(),
        "injections_today": db.query(models.InjectionLog).filter(
            models.InjectionLog.timestamp >= datetime.utcnow() - timedelta(days=1)).count(),
    }
    lines = [f"- #{r.log_no} {r.action_type}: {r.summary}" for r in recent]
    return {"answer": ("Recent activity:\n" + "\n".join(lines) +
                       f"\n\nOpen unresolved queries: {overview['open_unresolved']}. "
                       f"Injection attempts (24h): {overview['injections_today']}.")}
