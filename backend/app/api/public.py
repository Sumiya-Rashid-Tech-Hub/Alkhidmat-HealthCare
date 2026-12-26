from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db.database import get_db
from ..db import models
from ..security.auth import client_ip
from ..rag.pipeline import run_public_query, run_nearest_query
from ..rag.centers import load_centers

router = APIRouter(prefix="/api", tags=["public"])


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


@router.post("/chat")
def chat(req: ChatRequest, request: Request, db: Session = Depends(get_db)):
    result = run_public_query(req.message, db, ip=client_ip(request))
    return {
        "answer": result.answer,
        "sources": result.sources,
        "faq_hit": result.faq_hit,
        "centers": result.centers,
        "media": result.media,
        "unresolved": result.unresolved,
        "latency_ms": round(result.latency_ms, 1),
    }


@router.delete("/chat/history")
def delete_legacy_chat_history(session_id: str = Query(min_length=6, max_length=64),
                               db: Session = Depends(get_db)):
    db.query(models.ChatMessage).filter_by(session_id=session_id).delete(synchronize_session=False)
    db.commit()
    return {"deleted": True}


class LocationRequest(BaseModel):
    lat: float
    lng: float


@router.post("/nearest")
def nearest(req: LocationRequest, request: Request, db: Session = Depends(get_db)):
    result = run_nearest_query(req.lat, req.lng, db, ip=client_ip(request))
    return {
        "answer": result.answer,
        "centers": result.centers,
        "sources": result.sources,
        "latency_ms": round(result.latency_ms, 1),
    }


@router.get("/centers")
def centers():
    return {"centers": load_centers()}


@router.get("/health")
def health():
    return {"status": "ok"}
