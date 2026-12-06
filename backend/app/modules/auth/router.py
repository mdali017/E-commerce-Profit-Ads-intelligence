from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.modules.auth.schemas import (
    UserCreate,
    UserLogin,
    UserResponse,
    AuthMeResponse,
    ImpersonationContextSchema,
    Token,
)
from app.modules.auth.service import AuthService
from app.modules.auth.models import User
from app.modules.workspaces.models import Tenant

router = APIRouter(prefix="/auth", tags=["Authentication"])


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
            impersonated_by=payload.get("impersonated_by") or current_user.id,
        )

    return AuthMeResponse(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        phone_number=current_user.phone_number,
        is_active=current_user.is_active,
        is_superuser=current_user.is_superuser,
        created_at=current_user.created_at,
        impersonation=impersonation,
    )

