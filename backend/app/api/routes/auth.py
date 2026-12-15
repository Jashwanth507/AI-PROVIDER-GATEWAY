from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.auth.dependencies import get_current_user
from app.auth.google import GoogleAuthError, GoogleNotConfigured, verify_google_credential
from app.auth.service import (
    EmailAlreadyRegisteredError,
    TenantSlugConflictError,
    authenticate_user,
    register_tenant_owner,
)
from app.auth.tokens import create_access_token
from app.auth.passwords import hash_password, verify_password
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

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a tenant and its first owner",
)
def register(
    payload: RegisterRequest, db: Session = Depends(get_db)
) -> User:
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

    return user


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Exchange email and password for a JWT",
)
def login(
    payload: LoginRequest, db: Session = Depends(get_db)
) -> TokenResponse:
    if not settings.jwt_secret.get_secret_value():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT authentication is not configured",
        )

    user = authenticate_user(db, payload.email, payload.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token(
        user_id=user.id,
        tenant_id=user.tenant_id,
        role=user.role.value,
    )
    return TokenResponse(
        access_token=token,
        expires_in=settings.access_token_expire_minutes * 60,
    )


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
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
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
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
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
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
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


@router.post(
    "/google",
    response_model=TokenResponse,
    summary="Exchange a Google ID token for a gateway JWT",
)
async def google_login(
    payload: GoogleLoginRequest, db: Session = Depends(get_db)
) -> TokenResponse:
    """Sign in with Google for an existing, active gateway account.

    The browser gets an ID token from Google Identity Services (public client
    id only, no client secret); the backend verifies it with Google before
    issuing its own JWT. Unknown emails must register first.
    """
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google authentication is not configured",
        )
    try:
        identity = await verify_google_credential(payload.credential)
    except GoogleNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google authentication is not configured",
        ) from exc
    except GoogleAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google credential",
        ) from exc

    user = db.scalar(select(User).where(User.email == identity["email"]))
    tenant = db.get(Tenant, user.tenant_id) if user is not None else None
    if (
        user is None
        or user.status != UserStatus.ACTIVE
        or tenant is None
        or tenant.status != TenantStatus.ACTIVE
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No active account for this Google email; register first",
        )
    token = create_access_token(
        user_id=user.id, tenant_id=user.tenant_id, role=user.role.value
    )
    return TokenResponse(
        access_token=token,
        expires_in=settings.access_token_expire_minutes * 60,
    )
