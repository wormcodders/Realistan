import asyncio
import os

from fastapi import APIRouter, HTTPException, Request, Response

from app.core.auth import (
    SESSION_COOKIE_NAME,
    clear_login_failures,
    create_session_token,
    get_client_ip,
    is_login_rate_limited,
    is_request_authenticated,
    record_login_failure,
    verify_admin_password,
)
from app.core.config import is_truthy_env, settings
from app.schemas.all_schemas import AuthLoginRequest, AuthLoginResponse, AuthStatusResponse

router = APIRouter(prefix="/auth", tags=["Auth"])


def _is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto:
        return proto == "https"
    return request.url.scheme.lower() == "https"


@router.get("/status", response_model=AuthStatusResponse)
async def get_auth_status(request: Request):
    """Returns whether password login is required, configured, and active for the current session."""
    return AuthStatusResponse(
        authenticated=is_request_authenticated(request),
        auth_required=settings.is_auth_required(),
        password_configured=settings.is_password_configured(),
        on_render=is_truthy_env(os.environ.get("RENDER")),
    )


@router.post("/login", response_model=AuthLoginResponse)
async def login_with_password(payload: AuthLoginRequest, request: Request, response: Response):
    """Validates ADMIN_PASSWORD, sets an HttpOnly session cookie, and returns a bearer token."""
    on_render = is_truthy_env(os.environ.get("RENDER"))
    if not settings.is_password_configured():
        if on_render:
            raise HTTPException(
                status_code=503,
                detail="ADMIN_PASSWORD environment variable is not configured on this server.",
            )
        raise HTTPException(
            status_code=400,
            detail="ADMIN_PASSWORD is not configured; password login is disabled in local open mode.",
        )

    client_ip = get_client_ip(request)
    if is_login_rate_limited(client_ip):
        raise HTTPException(
            status_code=429,
            detail="Too many failed login attempts. Please wait 60 seconds and try again.",
        )

    if not verify_admin_password(payload.password):
        record_login_failure(client_ip)
        await asyncio.sleep(0.25)
        raise HTTPException(status_code=401, detail="Invalid admin password.")

    clear_login_failures(client_ip)
    token = create_session_token()
    max_age = max(300, int(settings.AUTH_SESSION_TTL_HOURS or 168) * 3600)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
    )
    return AuthLoginResponse(authenticated=True, token=token)


@router.post("/logout")
async def logout(response: Response):
    """Clears the active HttpOnly admin session cookie."""
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/", samesite="lax")
    return {"authenticated": False}
