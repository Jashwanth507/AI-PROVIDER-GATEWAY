from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.auth.dependencies import get_current_user
from app.auth.passwords import hash_password, verify_password
from app.auth.refresh import (
    issue_refresh_token,
    revoke_refresh_token,
    rotate_refresh_token,
)
from app.auth.service import (
    EmailAlreadyRegisteredError,
    GoogleAccountConflictError,
    TenantSlugConflictError,
    authenticate_user,
    register_tenant_owner,
    resolve_google_user,
)
from app.auth.tokens import create_access_token
from app.core.config import settings
from app.db.session import get_db
from app.models import Tenant, TenantStatus, User, UserStatus
from app.schemas.auth import (
    ChangePasswordRequest,
    GoogleLoginRequest,
    LoginRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.services import audit as audit_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _unauthorized(detail: str = "Invalid or missing credentials") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _access_token_for(user: User) -> str:
    return create_access_token(
        user_id=user.id, tenant_id=user.tenant_id, role=user.role.value
    )


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=_access_token_for(user),
        expires_in=settings.access_token_expire_minutes * 60,
    )


def _set_refresh_cookie(response: Response, raw: str) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=raw,
        max_age=settings.refresh_token_expire_days * 86400,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        # Cross-site (Vercel frontend → Render API) requires SameSite=None
        # together with Secure; same-site local dev keeps Lax.
        samesite="none" if settings.refresh_cookie_secure else "lax",
        path="/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(settings.refresh_cookie_name, path="/auth")


def _audit(db: Session, action: str, *, user: User | None = None, email: str | None = None) -> None:
    actor = (
        UserContext(
            user_id=user.id,
            tenant_id=user.tenant_id,
            role=user.role.value,
            email=user.email,
        )
        if user is not None
        else None
    )
    audit_service.record_audit(
        db,
        actor=actor,
        action=action,
        target_type="auth",
        target_id=(user.email if user is not None else email or "anonymous"),
        after={"email": user.email if user is not None else email},
    )
    db.commit()


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a tenant and its first user",
)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> User:
    try:
        _tenant, user = register_tenant_owner(
            db,
            name=payload.name,
            email=payload.email,
            password=payload.password,
            tenant_name=payload.tenant_name,
        )
    except EmailAlreadyRegisteredError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from exc
    except TenantSlugConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tenant slug conflict; please retry with a different tenant name",
        ) from exc

    _audit(db, "auth.register", user=user)
    return user


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Exchange email and password for a JWT (+ refresh cookie)",
)
def login(
    payload: LoginRequest, response: Response, db: Session = Depends(get_db)
) -> TokenResponse:
    if not settings.jwt_secret.get_secret_value():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT authentication is not configured",
        )

    user = authenticate_user(db, payload.email, payload.password)
    if user is None:
        # Generic message for wrong email, wrong password and lockout.
        _audit(db, "auth.failed_login", email=payload.email.strip().lower())
        raise _unauthorized("Invalid email or password")

    raw_refresh = issue_refresh_token(db, user.id)
    _set_refresh_cookie(response, raw_refresh)
    _audit(db, "auth.login", user=user)
    return _token_response(user)


@router.post(
    "/google",
    response_model=TokenResponse,
    summary="Exchange a Google ID token for a gateway JWT (+ refresh cookie)",
)
def google_login(
    payload: GoogleLoginRequest, response: Response, db: Session = Depends(get_db)
) -> TokenResponse:
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google authentication is not configured",
        )
    try:
        # Validates signature, issuer, audience and expiry against Google's keys.
        info = google_id_token.verify_oauth2_token(
            payload.id_token,
            google_requests.Request(),
            settings.google_client_id,
        )
    except ValueError as exc:
        _audit(db, "auth.failed_login", email="google")
        raise _unauthorized("Invalid Google credential") from exc

    email = info.get("email")
    if not info.get("email_verified") or not email:
        _audit(db, "auth.failed_login", email=str(email or "google"))
        raise _unauthorized("Google email is not verified")

    try:
        user = resolve_google_user(
            db,
            email=email,
            name=str(info.get("name") or ""),
            google_sub=str(info["sub"]),
        )
    except GoogleAccountConflictError as exc:
        _audit(db, "auth.failed_login", email=email)
        raise _unauthorized("Google account conflict") from exc

    if (
        user.status != UserStatus.ACTIVE
        or user.tenant is None
        or user.tenant.status != TenantStatus.ACTIVE
    ):
        _audit(db, "auth.failed_login", email=email)
        raise _unauthorized("Account is not active")

    raw_refresh = issue_refresh_token(db, user.id)
    _set_refresh_cookie(response, raw_refresh)
    _audit(db, "auth.google_login", user=user)
    return _token_response(user)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Rotate the refresh cookie and issue a new access token",
)
def refresh(
    response: Response,
    db: Session = Depends(get_db),
    refresh_cookie: str | None = Cookie(default=None, alias=settings.refresh_cookie_name),
) -> TokenResponse:
    if not refresh_cookie:
        raise _unauthorized("Missing refresh token")
    rotated = rotate_refresh_token(db, refresh_cookie)
    if rotated is None:
        _clear_refresh_cookie(response)
        raise _unauthorized("Invalid or expired refresh token")
    user, new_raw = rotated
    _set_refresh_cookie(response, new_raw)
    return _token_response(user)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the refresh token and clear its cookie",
)
def logout(
    response: Response,
    db: Session = Depends(get_db),
    refresh_cookie: str | None = Cookie(default=None, alias=settings.refresh_cookie_name),
) -> None:
    if refresh_cookie:
        revoke_refresh_token(db, refresh_cookie)
    _clear_refresh_cookie(response)
    _audit(db, "auth.logout")


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Current authenticated user",
)
def me(
    context: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    user = db.get(User, context.user_id)
    if user is None:
        raise _unauthorized()
    return user


@router.patch(
    "/me",
    response_model=UserResponse,
    summary="Update your profile name",
)
def update_me(
    payload: ProfileUpdateRequest,
    context: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    user = db.get(User, context.user_id)
    if user is None:
        raise _unauthorized()
    user.full_name = payload.name
    db.commit()
    db.refresh(user)
    return user


@router.post(
    "/change-password",
    summary="Change your password (current password required)",
)
def change_password(
    payload: ChangePasswordRequest,
    context: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    user = db.get(User, context.user_id)
    if user is None:
        raise _unauthorized()
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    if payload.current_password == payload.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from the current one",
        )
    user.password_hash = hash_password(payload.new_password)
    db.commit()
    return {"detail": "Password updated"}
