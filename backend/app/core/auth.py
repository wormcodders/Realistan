import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from fastapi import Request

from app.core.config import settings

SESSION_COOKIE_NAME = "realistan_session"
_AUTH_SALT = b"realistan-studio-admin-session-v1"
_MAX_FAILED_ATTEMPTS = 10
_RATE_WINDOW_SECONDS = 60.0
_FAILED_LOGINS: Dict[str, Deque[float]] = defaultdict(deque)


def _get_signing_key() -> Optional[bytes]:
    admin_pw = settings.get_admin_password()
    auth_secret = (settings.AUTH_SECRET or "").strip()
    if not admin_pw and not auth_secret:
        return None
    material = f"{auth_secret}:{admin_pw}".encode("utf-8") + _AUTH_SALT
    return hashlib.sha256(material).digest()


def verify_admin_password(candidate: str) -> bool:
    expected = settings.get_admin_password()
    if not expected or not isinstance(candidate, str):
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def create_session_token() -> str:
    signing_key = _get_signing_key()
    if not signing_key:
        raise RuntimeError("Cannot mint auth session token when ADMIN_PASSWORD is not configured.")

    ttl_seconds = max(300, int(settings.AUTH_SESSION_TTL_HOURS or 168) * 3600)
    payload = {
        "sub": "admin",
        "exp": int(time.time()) + ttl_seconds,
        "nonce": secrets.token_hex(8),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig = hmac.new(signing_key, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_session_token(token: Optional[str]) -> bool:
    if not token or "." not in token:
        return False
    signing_key = _get_signing_key()
    if not signing_key:
        return False

    try:
        payload_b64, sig = token.split(".", 1)
        expected_sig = hmac.new(signing_key, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return False

        padding = "=" * ((4 - len(payload_b64) % 4) % 4)
        payload_raw = base64.urlsafe_b64decode((payload_b64 + padding).encode("ascii"))
        payload = json.loads(payload_raw.decode("utf-8"))
        if payload.get("sub") != "admin":
            return False
        exp = int(payload.get("exp", 0))
        return exp > int(time.time())
    except Exception:
        return False


def extract_request_token(request: Request) -> Optional[str]:
    auth_header = (request.headers.get("authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    cookie_val = (request.cookies.get(SESSION_COOKIE_NAME) or "").strip()
    return cookie_val or None


def is_request_authenticated(request: Request) -> bool:
    if not settings.is_auth_required():
        return True
    if not settings.is_password_configured():
        return False
    token = extract_request_token(request)
    return verify_session_token(token)


def is_protected_path(path: str) -> bool:
    clean = path or "/"
    if clean in {"/api/v1/auth/status", "/api/v1/auth/login", "/api/v1/auth/logout"}:
        return False
    if clean == "/health":
        return False
    if (
        clean == "/api"
        or clean.startswith("/api/")
        or clean == "/media"
        or clean.startswith("/media/")
        or clean == "/sfx_cache"
        or clean.startswith("/sfx_cache/")
    ):
        return True
    if clean in {"/docs", "/redoc", "/openapi.json"} or clean.startswith(("/docs/", "/redoc/")):
        return True
    return False


def get_client_ip(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def is_login_rate_limited(client_ip: str) -> bool:
    now = time.monotonic()
    q = _FAILED_LOGINS[client_ip]
    while q and (now - q[0]) > _RATE_WINDOW_SECONDS:
        q.popleft()
    return len(q) >= _MAX_FAILED_ATTEMPTS


def record_login_failure(client_ip: str) -> None:
    now = time.monotonic()
    q = _FAILED_LOGINS[client_ip]
    while q and (now - q[0]) > _RATE_WINDOW_SECONDS:
        q.popleft()
    q.append(now)


def clear_login_failures(client_ip: str) -> None:
    _FAILED_LOGINS.pop(client_ip, None)


def clear_all_login_rate_limits() -> None:
    _FAILED_LOGINS.clear()
