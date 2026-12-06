from typing import Optional
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.modules.auth.schemas import (
    AuthActionResponse,
    AuthMeResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    ImpersonationContextSchema,
    ResetPasswordRequest,
    ResetPasswordVerifyResponse,
    Token,
    UserCreate,
    UserLogin,
    UserProfileUpdate,
)
from app.modules.auth.service import AuthService
from app.modules.auth.models import User
from app.modules.workspaces.models import Tenant

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _extract_client_ip(request: Request) -> Optional[str]:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


async def _build_auth_me_response(
    request: Request,
    db: AsyncSession,
    user: User,
) -> AuthMeResponse:
    payload = getattr(request.state, "token_payload", {}) or {}
    impersonation = None
    if payload.get("token_type") == "impersonation":
        imp_tenant_id = payload.get("impersonated_tenant_id")
        tenant_name = None
        if imp_tenant_id:
            t_res = await db.execute(select(Tenant.name).where(Tenant.id == imp_tenant_id))
            tenant_name = t_res.scalar()
        impersonation = ImpersonationContextSchema(
            active=True,
            tenant_id=imp_tenant_id or "",
            tenant_name=tenant_name,
            read_only=bool(payload.get("read_only", True)),
            impersonated_by=payload.get("impersonated_by") or user.id,
        )

    return AuthMeResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        phone_number=user.phone_number,
        is_active=user.is_active,
        is_superuser=user.is_superuser,
        created_at=user.created_at,
        impersonation=impersonation,
    )


@router.post("/signup", response_model=Token, status_code=status.HTTP_201_CREATED)
async def signup(user_in: UserCreate, db: AsyncSession = Depends(get_db)):
    """Register a new user and automatically provision their default workspace."""
    return await AuthService.register_user(db, user_in)


@router.post("/login", response_model=Token)
async def login(login_data: UserLogin, db: AsyncSession = Depends(get_db)):
    """Authenticate a user with email and password."""
    return await AuthService.authenticate(db, login_data)


@router.get("/me", response_model=AuthMeResponse)
async def get_current_user_profile(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve the currently authenticated user's profile and active impersonation state."""
    return await _build_auth_me_response(request, db, current_user)


@router.patch("/profile", response_model=AuthMeResponse)
async def update_current_user_profile(
    profile_in: UserProfileUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update the authenticated user's full name and phone number."""
    updated = await AuthService.update_profile(db, current_user, profile_in)
    return await _build_auth_me_response(request, db, updated)


@router.post("/change-password", response_model=AuthActionResponse)
async def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Change the authenticated user's password after verifying their current password."""
    return await AuthService.change_password(db, current_user, payload)


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Initiate self-serve password reset email without exposing account existence."""
    return await AuthService.request_password_reset(
        db=db,
        email=payload.email,
        request_ip=_extract_client_ip(request),
    )


@router.get("/reset-password/verify", response_model=ResetPasswordVerifyResponse)
async def verify_reset_password_token(
    token: str = Query(..., min_length=10),
    db: AsyncSession = Depends(get_db),
):
    """Validate whether a password reset token is active before displaying the reset form."""
    return await AuthService.verify_reset_token(db, token)


@router.post("/reset-password", response_model=AuthActionResponse)
async def reset_password(
    payload: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    """Consume a valid single-use reset token and set a new password."""
    return await AuthService.reset_password(db, payload)

