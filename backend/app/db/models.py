import uuid
from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Text, Float, Boolean, DateTime, ForeignKey,
)
from sqlalchemy.orm import relationship
from .database import Base


def _uuid():
    return uuid.uuid4().hex


def _now():
    return datetime.utcnow()


class AuditLog(Base):
    """Immutable read-only audit history log."""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    log_no = Column(Integer, unique=True, index=True)  # assigned sequentially
    timestamp = Column(DateTime, default=_now, index=True)
    actor = Column(String(128), default="system")
    action_type = Column(String(64), index=True)
    summary = Column(Text)
    # staging payload ref for paused agentic jobs
    staging_ref = Column(String(256), nullable=True)
    continue_active = Column(Boolean, default=False)


class QueryLog(Base):
    __tablename__ = "query_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=_now, index=True)
    question = Column(Text)
    answer = Column(Text, nullable=True)
    source_files = Column(Text, nullable=True)  # comma separated
    faq_hit = Column(Boolean, default=False)
    injection_blocked = Column(Boolean, default=False)
    refusal = Column(Text, nullable=True)
    latency_ms = Column(Float, default=0.0)
    ip_address = Column(String(64), nullable=True)
    mode = Column(String(16), default="public")  # public | admin
    resolved = Column(Boolean, default=True)
    rag_scores = Column(Text, nullable=True)  # json: faithfulness etc.


class UnresolvedQuery(Base):
    __tablename__ = "unresolved_queries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=_now, index=True)
    question = Column(Text)
    status = Column(String(16), default="open")  # open | resolved
    resolved_at = Column(DateTime, nullable=True)
    kb_file = Column(String(256), nullable=True)


class InjectionLog(Base):
    __tablename__ = "injection_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=_now, index=True)
    query = Column(Text)
    refusal = Column(Text)
    ip_address = Column(String(64), nullable=True)


class TrustedIP(Base):
    __tablename__ = "trusted_ips"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ip_address = Column(String(64), unique=True, index=True)
    added_at = Column(DateTime, default=_now)
    note = Column(String(256), nullable=True)


class LoginAttempt(Base):
    __tablename__ = "login_attempts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ip_address = Column(String(64), index=True)
    success = Column(Boolean, default=False)
    timestamp = Column(DateTime, default=_now, index=True)
    browser = Column(String(256), nullable=True)


class RevokedToken(Base):
    __tablename__ = "revoked_tokens"

    id = Column(Integer, primary_key=True, autoincrement=True)
    jti = Column(String(64), unique=True, index=True)
    revoked_at = Column(DateTime, default=_now)


class SessionRecord(Base):
    __tablename__ = "sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    jti = Column(String(64), unique=True, index=True)
    ip_address = Column(String(64))
    user_agent = Column(String(512), nullable=True)
    created_at = Column(DateTime, default=_now)
    revoked = Column(Boolean, default=False)


class AgentJob(Base):
    """Staging payloads for LangGraph human-in-the-loop data gathering."""
    __tablename__ = "agent_jobs"

    id = Column(String(64), primary_key=True, default=_uuid)
    status = Column(String(32), default="pending_approval")  # pending_approval | approved | paused | completed
    urls = Column(Text)  # json list
    diff_payload = Column(Text, nullable=True)  # json: proposed file updates
    stop_reason = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)


class ScrapedPage(Base):
    """Structured data captured by the site scraper (services, media, contacts, events)."""
    __tablename__ = "scraped_pages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    url = Column(String(512), unique=True, index=True)
    slug = Column(String(128), index=True)
    title = Column(String(512), nullable=True)
    payload = Column(Text)  # json: text, images, videos, contacts, locations, events, logo
    scraped_at = Column(DateTime, default=_now)


class ChatMessage(Base):
    """Legacy chat rows retained only so they can be cleared on refresh."""
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), index=True)
    role = Column(String(16))          # user | assistant
    content = Column(Text)
    sources = Column(Text)             # json list of source files
    faq_hit = Column(Boolean, default=False)
    timestamp = Column(DateTime, default=_now)


class AgentEvent(Base):
    """Live progress events for the agentic gather workflow (powers the popup UI)."""
    __tablename__ = "agent_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(64), index=True)
    timestamp = Column(DateTime, default=_now)
    agent = Column(String(64))   # supervisor | scraper | writer | approval
    message = Column(Text)
    kind = Column(String(16), default="info")  # info | success | warn


class AdminNotification(Base):
    __tablename__ = "admin_notifications"

    id = Column(Integer, primary_key=True, autoincrement=True)
    kind = Column(String(32), index=True)  # unrecognized_ip | security_alert | info
    ip_address = Column(String(64), nullable=True)
    detail = Column(Text, nullable=True)
    jti = Column(String(64), nullable=True)
    acknowledged = Column(Boolean, default=False)
    created_at = Column(DateTime, default=_now, index=True)
