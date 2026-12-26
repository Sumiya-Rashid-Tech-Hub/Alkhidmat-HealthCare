"""LangGraph Supervisor multi-agent workflow with Human-in-the-Loop interrupts.

Graph: scrape_diff -> writer -> approval interrupt -> save
Only ever invoked from /admin (gather button or Admin Ask AI).
"""
import json
from pathlib import Path
from typing import TypedDict, Optional, Literal

from langgraph.graph import StateGraph, END
from langgraph.types import interrupt

from ..core.config import get_settings
from ..db.database import SessionLocal
from ..db import models
from ..rag.vectorstore import get_vector_store
from .scraper import fetch_page, diff_against_kb

settings = get_settings()


class AgentState(TypedDict, total=False):
    job_id: str
    urls: list[str]
    scraped: list[dict]
    diff: list[dict]
    staging: list[dict]          # proposed file writes (not yet on disk)
    approval: dict               # {approved: bool, reason: str}
    result: str


def _event(job_id: str, agent: str, message: str, kind: str = "info"):
    """Append a live progress event for the admin popup. Commits immediately."""
    try:
        db = SessionLocal()
        try:
            db.add(models.AgentEvent(job_id=job_id, agent=agent, message=message, kind=kind))
            db.commit()
        finally:
            db.close()
    except Exception:
        pass


def _load_job(job_id: str):
    db = SessionLocal()
    try:
        return db.query(models.AgentJob).filter_by(id=job_id).first()
    finally:
        db.close()


def _save_job(job_id: str, **fields):
    db = SessionLocal()
    try:
        job = db.query(models.AgentJob).filter_by(id=job_id).first()
        if job:
            for k, v in fields.items():
                setattr(job, k, v)
            db.commit()
    finally:
        db.close()


def _audit(action: str, summary: str, actor: str = "agent", staging_ref: str | None = None,
           continue_active: bool = False):
    db = SessionLocal()
    try:
        last = db.query(models.AuditLog).order_by(models.AuditLog.log_no.desc()).first()
        log_no = (last.log_no + 1) if last and last.log_no else 1
        db.add(models.AuditLog(log_no=log_no, actor=actor, action_type=action,
                               summary=summary, staging_ref=staging_ref,
                               continue_active=continue_active))
        db.commit()
        return log_no
    finally:
        db.close()


# ---------------- Nodes ----------------

def scrape_diff_node(state: AgentState) -> AgentState:
    """Scraper/Diff agent: fetch URLs, diff strictly vs existing KB."""
    job_id = state.get("job_id", "")
    _event(job_id, "supervisor", f"Supervisor assigned Scraper/Diff agent — fetching {len(state.get('urls', []))} URL(s)")
    # ensure this event is committed before starting blocking fetch
    import time; time.sleep(0.05)
    kb = settings.kb_path
    existing = {f.name: f.read_text(encoding="utf-8") for f in kb.glob("*.md")}
    scraped, diffs = [], []
    for idx, url in enumerate(state["urls"], 1):
        _event(job_id, "scraper", f"Scraper fetching {idx}/{len(state['urls'])}: {url}")
        try:
            page = fetch_page(url)
        except Exception as e:
            diffs.append({"url": url, "error": str(e)[:200]})
            _event(job_id, "scraper", f"Failed: {url} — {str(e)[:80]}", "warn")
            continue
        scraped.append({"url": page["url"], "title": page.get("title", "")})
        d = diff_against_kb(page, existing)
        n = len(d.get("new_facts", []))
        _event(job_id, "scraper", f"Extracted {n} new fact(s) from {page.get('title') or url}",
               "success" if n else "info")
        if d["new_facts"]:
            diffs.append(d)
    _event(job_id, "supervisor", f"Diff complete — {len(diffs)} page(s) with new data; handing to Writer agent")
    state["scraped"] = scraped
    state["diff"] = diffs
    return state


def writer_node(state: AgentState) -> AgentState:
    """Writer agent: stage proposed KB updates. Does NOT write to disk."""
    job_id = state.get("job_id", "")
    _event(job_id, "writer", "Writer agent preparing staged updates (nothing written to disk yet)")
    staging = []
    for d in state.get("diff", []):
        if d.get("error"):
            continue
        facts = d.get("new_facts", [])
        if not facts:
            continue
        # propose appending to best matched file, else a new file per URL slug
        target = None
        if d.get("matched_files"):
            target = d["matched_files"][0]
        else:
            slug = "".join(ch if ch.isalnum() else "-" for ch in d.get("title", "page"))[:40].strip("-").lower()
            target = f"scraped-{slug or 'page'}.md"
        staging.append({
            "file": target,
            "action": "append" if target in [f.name for f in settings.kb_path.glob('*.md')] else "create",
            "url": d["url"],
            "title": d.get("title", ""),
            "facts": facts,
            "images": d.get("images", [])[:10],
            "videos": d.get("videos", [])[:10],
        })
    state["staging"] = staging
    _event(job_id, "writer", f"Staged {len(staging)} file update(s); requesting human approval",
           "success" if staging else "warn")
    return state


def noop_node(state: AgentState) -> AgentState:
    """Nothing new found — clean stop, no approval needed."""
    _event(state.get("job_id", ""), "supervisor",
           "No new or changed facts found — nothing to update", "info")
    _save_job(state["job_id"], status="completed",
              diff_payload=json.dumps([]))
    _audit("agent_noop", "Data gathering found nothing new", actor="admin-agent",
           staging_ref=state["job_id"])
    state["result"] = "No new data found."
    return state


def approval_node(state: AgentState) -> AgentState:
    """Human-in-the-loop interrupt: show diff, wait for admin approve/disapprove."""
    decision = interrupt({
        "type": "approval",
        "job_id": state["job_id"],
        "staging": state.get("staging", []),
        "scraped": state.get("scraped", []),
    })
    state["approval"] = decision or {"approved": False, "reason": "no response"}
    _event(state.get("job_id", ""), "supervisor",
           "Human approval received: " + ("APPROVED — saving to KB" if state["approval"].get("approved")
                                          else f"DISAPPROVED — {state['approval'].get('reason','')}"),
           "success" if state["approval"].get("approved") else "warn")
    return state


def _write_staging(staging: list[dict]) -> list[str]:
    """Write staged KB updates to disk and update the vector index."""
    kb = settings.kb_path
    saved = []
    for item in staging:
        path = kb / item["file"]
        block = f"\n\n## {item.get('title') or item['url']}\nSource: {item['url']}\n\n" + \
                "\n".join(f"- {f}" for f in item["facts"])
        if item.get("images"):
            block += "\n\nImages: " + ", ".join(item["images"][:5])
        if item.get("videos"):
            block += "\n\nVideos: " + ", ".join(item["videos"][:5])
        if path.exists():
            with path.open("a", encoding="utf-8") as f:
                f.write(block)
        else:
            path.write_text(f"# {item.get('title') or item['file']}\n{block}\n", encoding="utf-8")
        saved.append(item["file"])
    vs = get_vector_store()
    texts = [(f"{i.get('title','')}\n" + "\n".join(i["facts"]), i["file"]) for i in staging]
    try:
        vs.add_texts(texts)
    except Exception:
        pass
    return saved


def apply_decision(job_id: str, approved: bool, reason: str = "") -> dict:
    """Deterministically resolve a pending approval using the stored staging payload.
    Mirrors the graph's save/pause nodes — used by the admin decision endpoint."""
    db = SessionLocal()
    try:
        job = db.query(models.AgentJob).filter_by(id=job_id).first()
        if not job:
            return {"error": "job not found"}
        staging = json.loads(job.diff_payload) if job.diff_payload else []
    finally:
        db.close()

    if approved:
        saved = _write_staging(staging)
        _save_job(job_id, status="completed", diff_payload=json.dumps(staging))
        _audit("agent_save", f"Agent saved KB updates to: {', '.join(saved)}",
               actor="admin-agent", staging_ref=job_id)
        _event(job_id, "writer", "Saved approved updates to KB and rebuilt index", "success")
        _event(job_id, "supervisor", f"Completed: updated {len(saved)} file(s)", "success")
        return {"status": "completed", "result": f"Updated {len(saved)} file(s): {', '.join(saved)}"}

    _save_job(job_id, status="paused", stop_reason=reason,
              diff_payload=json.dumps(staging))
    _pause_audit(job_id, reason)
    _event(job_id, "supervisor", f"Disapproved — paused: {reason}", "warn")
    return {"status": "paused", "reason": reason}


def _pause_audit(job_id: str, reason: str):
    db = SessionLocal()
    try:
        for log in db.query(models.AuditLog).filter(
                models.AuditLog.staging_ref == job_id,
                models.AuditLog.action_type == "agent_paused"):
            log.continue_active = False
        last = db.query(models.AuditLog).order_by(models.AuditLog.log_no.desc()).first()
        log_no = (last.log_no + 1) if last and last.log_no else 1
        db.add(models.AuditLog(log_no=log_no, actor="admin-agent",
                               action_type="agent_paused",
                               summary=f"Data gathering paused: {reason}",
                               staging_ref=job_id, continue_active=True))
        db.commit()
    finally:
        db.close()


def save_node(state: AgentState) -> AgentState:
    """Only reached when approved. Writes files, updates index, logs success."""
    _event(state.get("job_id", ""), "writer", "Saving approved updates to knowledge base and rebuilding index")
    saved = _write_staging(state.get("staging", []))
    _save_job(state["job_id"], status="completed",
              diff_payload=json.dumps(state.get("staging", [])))
    _audit("agent_save", f"Agent saved KB updates to: {', '.join(saved)}",
           actor="admin-agent", staging_ref=state["job_id"])
    state["result"] = f"Updated {len(saved)} file(s): {', '.join(saved)}"
    _event(state.get("job_id", ""), "supervisor", state["result"], "success")
    return state


def disapprove_node(state: AgentState) -> AgentState:
    """Reached when approval denied: pause job, keep staging payload, log failure."""
    reason = state.get("approval", {}).get("reason", "disapproved by admin")
    _save_job(state["job_id"], status="paused", stop_reason=reason,
              diff_payload=json.dumps(state.get("staging", [])))
    _pause_audit(state["job_id"], reason)
    state["result"] = f"Paused: {reason}"
    return state


def route_after_approval(state: AgentState) -> Literal["save", "pause"]:
    return "save" if state.get("approval", {}).get("approved") else "pause"


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("scrape_diff", scrape_diff_node)
    g.add_node("writer", writer_node)
    g.add_node("approval", approval_node)
    g.add_node("save", save_node)
    g.add_node("pause", disapprove_node)
    g.add_node("noop", noop_node)
    g.set_entry_point("scrape_diff")
    g.add_edge("scrape_diff", "writer")
    g.add_conditional_edges("writer", lambda s: "approval" if s.get("staging") else "noop",
                            {"approval": "approval", "noop": "noop"})
    g.add_conditional_edges("approval", route_after_approval, {"save": "save", "pause": "pause"})
    g.add_edge("save", END)
    g.add_edge("pause", END)
    g.add_edge("noop", END)
    # persistent checkpointer so interrupts survive restarts
    try:
        import sqlite3
        from langgraph.checkpoint.sqlite import SqliteSaver
        db_path = Path(settings.data_path) / "langgraph.db"
        conn = sqlite3.connect(str(db_path), check_same_thread=False)
        saver = SqliteSaver(conn)
        saver.setup()
    except Exception:
        from langgraph.checkpoint.memory import MemorySaver
        saver = MemorySaver()
    return g.compile(checkpointer=saver)


graph = build_graph()


def _hit_interrupt(out) -> bool:
    return isinstance(out, dict) and "__interrupt__" in out


def start_gather(job_id: str, urls: list[str]):
    """Run graph until the approval interrupt; persist staging payload on the job."""
    _save_job(job_id, urls=json.dumps(urls), status="running")
    config = {"configurable": {"thread_id": job_id}}
    out = graph.invoke({"job_id": job_id, "urls": urls}, config)
    if _hit_interrupt(out):
        staging = out.get("staging") if isinstance(out, dict) else None
        _save_job(job_id, status="pending_approval",
                  diff_payload=json.dumps(staging or []))
    return out
