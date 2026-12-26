import uuid
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from passlib.hash import bcrypt
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..db.database import get_db
from ..db import models

settings = get_settings()
bearer = HTTPBearer(auto_error=False)
ALGO = "HS256"


def verify_password(plain: str, hashed: str) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.verify(plain, hashed)
    except Exception:
        return False


def create_token(jti: str, expires_minutes: Optional[int] = None) -> str:
    exp = datetime.utcnow() + timedelta(minutes=expires_minutes or settings.jwt_expire_minutes)
    return jwt.encode({"sub": settings.admin_username, "jti": jti, "exp": exp},
                      settings.jwt_secret, algorithm=ALGO)


def decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[ALGO])
    except JWTError:
        return None


def client_ip(request: Request) -> str:
    """Respect X-Forwarded-For behind a reverse proxy."""
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def is_locked_out(db: Session, ip: str) -> bool:
    cutoff = datetime.utcnow() - timedelta(minutes=settings.lockout_window_minutes)
    recent = (db.query(models.LoginAttempt)
              .filter(models.LoginAttempt.ip_address == ip,
                      models.LoginAttempt.timestamp >= cutoff,
                      models.LoginAttempt.success.is_(False))
              .count())
    return recent >= settings.lockout_max_attempts


def record_attempt(db: Session, ip: str, success: bool, ua: str = ""):
    db.add(models.LoginAttempt(ip_address=ip, success=success,
                               browser=(ua or "")[:256]))
    if success:
        # counter resets on success: delete prior failures in window
        cutoff = datetime.utcnow() - timedelta(minutes=settings.lockout_window_minutes)
        (db.query(models.LoginAttempt)
         .filter(models.LoginAttempt.ip_address == ip,
                 models.LoginAttempt.timestamp >= cutoff,
                 models.LoginAttempt.success.is_(False))
         .delete(synchronize_session=False))
    db.commit()


def is_trusted_ip(db: Session, ip: str) -> bool:
    if ip in settings.trusted_ip_set:
        return True
    return db.query(models.TrustedIP).filter_by(ip_address=ip).first() is not None


def revoke_jti(db: Session, jti: str):
    if not db.query(models.RevokedToken).filter_by(jti=jti).first():
        db.add(models.RevokedToken(jti=jti))
    sess = db.query(models.SessionRecord).filter_by(jti=jti).first()
    if sess:
        sess.revoked = True
    db.commit()


def get_admin(request: Request,
              creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
              db: Session = Depends(get_db)) -> dict:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing token")
    payload = decode_token(creds.credentials)
    if not payload:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token")
    jti = payload.get("jti")
    if jti and db.query(models.RevokedToken).filter_by(jti=jti).first():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token revoked")
    sess = db.query(models.SessionRecord).filter_by(jti=jti).first()
    if sess and sess.revoked:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session revoked")
    # also require the request IP to match the session's original IP for extra safety
    if sess and sess.ip_address != client_ip(request):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Session IP mismatch")
    return payload


def new_session(db: Session, request: Request) -> tuple[str, str]:
    jti = uuid.uuid4().hex
    token = create_token(jti)
    db.add(models.SessionRecord(jti=jti, ip_address=client_ip(request),
                                user_agent=request.headers.get("user-agent", "")[:512]))
    db.commit()
    return token, jti
