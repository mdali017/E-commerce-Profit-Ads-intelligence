import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional
from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from fastapi import HTTPException, status

from app.core.config import settings
from app.core.mailer import is_email_delivery_configured, send_email
from app.core.security import get_password_hash, verify_password, create_access_token
from app.modules.auth.models import PasswordResetToken, User
from app.modules.auth.schemas import (
    AuthActionResponse,
    ChangePasswordRequest,
    ForgotPasswordResponse,
    ResetPasswordRequest,
    ResetPasswordVerifyResponse,
    Token,
    UserCreate,
    UserLogin,
    UserProfileUpdate,
)
from app.modules.workspaces.models import Tenant, Membership, UserRole, TenantStatus, PlanTier, PLAN_TIER_DEFAULTS


def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    if len(local) <= 1:
        masked_local = "*"
    else:
        masked_local = f"{local[0]}***"
    return f"{masked_local}@{domain}" if domain else masked_local


class AuthService:
    @staticmethod
    async def register_user(db: AsyncSession, user_in: UserCreate) -> Token:
        normalized_email = user_in.email.strip().lower()
        # Check if email exists (case-insensitive)
        result = await db.execute(select(User).where(func.lower(User.email) == normalized_email))
        if result.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A user with this email already exists."
            )

        # Create user
        user = User(
            email=normalized_email,
            hashed_password=get_password_hash(user_in.password),
            full_name=user_in.full_name.strip() if user_in.full_name else None,
            phone_number=user_in.phone_number.strip() if user_in.phone_number else None,
        )
        db.add(user)
        await db.flush()

        # Create default workspace for new user
        slug = normalized_email.split("@")[0].lower() + "-store"
        # Check slug collision
        slug_check = await db.execute(select(Tenant).where(Tenant.slug == slug))
        if slug_check.scalars().first():
            slug = f"{slug}-{user.id[:6]}"

        tenant = Tenant(
            name=f"{user.full_name or 'My'} Workspace",
            slug=slug,
            currency="BDT",
            timezone="Asia/Dhaka",
            status=TenantStatus.ACTIVE.value,
            plan_tier=PlanTier.FREE.value,
            limits=dict(PLAN_TIER_DEFAULTS[PlanTier.FREE.value]),
        )
        db.add(tenant)
        await db.flush()

        # Add owner membership
        membership = Membership(
            tenant_id=tenant.id,
            user_id=user.id,
            role=UserRole.OWNER,
        )
        db.add(membership)
        await db.commit()
        await db.refresh(user)

        token = create_access_token(subject=user.id)
        return Token(
            access_token=token,
            token_type="bearer",
            user=user,
            active_tenant_id=tenant.id,
        )

    @staticmethod
    async def authenticate(db: AsyncSession, login_data: UserLogin) -> Token:
        normalized_email = login_data.email.strip().lower()
        result = await db.execute(select(User).where(func.lower(User.email) == normalized_email))
        user = result.scalars().first()
        if not user or not verify_password(login_data.password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect email or password."
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Inactive user account."
            )

        # Retrieve active workspace membership for this user
        mem_res = await db.execute(
            select(Membership)
            .options(selectinload(Membership.tenant))
            .where(Membership.user_id == user.id)
            .order_by(Membership.created_at.asc())
        )
        membership = mem_res.scalars().first()
        active_tenant_id = None

        if membership:
            active_tenant_id = membership.tenant_id
        else:
            # Auto-provision default workspace if none exists for this user
            slug = user.email.split("@")[0].lower() + "-store"
            slug_check = await db.execute(select(Tenant).where(Tenant.slug == slug))
            if slug_check.scalars().first():
                slug = f"{slug}-{user.id[:6]}"
            tenant = Tenant(
                name=f"{user.full_name or 'My'} Workspace",
                slug=slug,
                currency="BDT",
                timezone="Asia/Dhaka",
                status=TenantStatus.ACTIVE.value,
                plan_tier=PlanTier.FREE.value,
                limits=dict(PLAN_TIER_DEFAULTS[PlanTier.FREE.value]),
            )
            db.add(tenant)
            await db.flush()
            membership = Membership(
                tenant_id=tenant.id,
                user_id=user.id,
                role=UserRole.OWNER,
            )
            db.add(membership)
            await db.commit()
            active_tenant_id = tenant.id

        token = create_access_token(subject=user.id)
        return Token(
            access_token=token,
            token_type="bearer",
            user=user,
            active_tenant_id=active_tenant_id,
        )

    @staticmethod
    async def update_profile(
        db: AsyncSession, user: User, profile_in: UserProfileUpdate
    ) -> User:
        if profile_in.full_name is not None:
            cleaned_name = profile_in.full_name.strip()
            if not cleaned_name:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Full name cannot be empty.",
                )
            user.full_name = cleaned_name

        if profile_in.phone_number is not None:
            cleaned_phone = profile_in.phone_number.strip()
            user.phone_number = cleaned_phone or None

        await db.commit()
        await db.refresh(user)
        return user

    @staticmethod
    async def change_password(
        db: AsyncSession, user: User, payload: ChangePasswordRequest
    ) -> AuthActionResponse:
        if not verify_password(payload.current_password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is incorrect.",
            )
        if payload.new_password == payload.current_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="New password must be different from your current password.",
            )

        now = datetime.utcnow()
        user.hashed_password = get_password_hash(payload.new_password)
        await db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        await db.commit()
        return AuthActionResponse(message="Password updated successfully.")

    @staticmethod
    async def request_password_reset(
        db: AsyncSession,
        email: str,
        request_ip: Optional[str] = None,
    ) -> ForgotPasswordResponse:
        generic_msg = (
            "If an account exists for that email address, password reset instructions have been sent."
        )
        normalized_email = email.strip().lower()
        res = await db.execute(select(User).where(func.lower(User.email) == normalized_email))
        user = res.scalars().first()

        if not user or not user.is_active:
            return ForgotPasswordResponse(message=generic_msg)

        now = datetime.utcnow()
        await db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=now)
        )

        raw_token = secrets.token_urlsafe(32)
        reset_record = PasswordResetToken(
            user_id=user.id,
            token_hash=_hash_reset_token(raw_token),
            expires_at=now + timedelta(minutes=settings.PASSWORD_RESET_EXPIRE_MINUTES),
            requested_ip=request_ip,
        )
        db.add(reset_record)
        await db.commit()

        reset_url = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={raw_token}"
        ttl = settings.PASSWORD_RESET_EXPIRE_MINUTES
        display_name = user.full_name or "there"
        html_body = (
            f"<p>Hi {display_name},</p>"
            "<p>We received a request to reset your ProfitPulse password.</p>"
            f'<p><a href="{reset_url}">Reset your password</a> (valid for {ttl} minutes).</p>'
            "<p>If you did not request this, you can safely ignore this email.</p>"
        )
        text_body = (
            f"Hi {display_name},\n\n"
            f"Reset your ProfitPulse password (valid for {ttl} minutes):\n{reset_url}\n\n"
            "If you did not request this, ignore this email."
        )
        await send_email(
            to_email=user.email,
            subject="Reset your ProfitPulse password",
            html_body=html_body,
            text_body=text_body,
        )

        allow_dev_preview = (
            settings.ENVIRONMENT != "production"
            and settings.DEBUG
            and not is_email_delivery_configured()
        )
        return ForgotPasswordResponse(
            message=generic_msg,
            dev_reset_token=raw_token if allow_dev_preview else None,
            dev_reset_url=reset_url if allow_dev_preview else None,
        )

    @staticmethod
    async def verify_reset_token(
        db: AsyncSession, raw_token: str
    ) -> ResetPasswordVerifyResponse:
        token_hash = _hash_reset_token(raw_token.strip())
        res = await db.execute(
            select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
        )
        record = res.scalars().first()
        if not record:
            return ResetPasswordVerifyResponse(valid=False, reason="Invalid reset link.")
        if record.used_at is not None:
            return ResetPasswordVerifyResponse(
                valid=False, reason="This reset link has already been used."
            )
        if record.expires_at < datetime.utcnow():
            return ResetPasswordVerifyResponse(valid=False, reason="This reset link has expired.")

        user_res = await db.execute(select(User).where(User.id == record.user_id))
        user = user_res.scalars().first()
        if not user or not user.is_active:
            return ResetPasswordVerifyResponse(valid=False, reason="Account is unavailable.")

        return ResetPasswordVerifyResponse(valid=True, email_hint=_mask_email(user.email))

    @staticmethod
    async def reset_password(
        db: AsyncSession, payload: ResetPasswordRequest
    ) -> AuthActionResponse:
        now = datetime.utcnow()
        token_hash = _hash_reset_token(payload.token.strip())
        res = await db.execute(
            select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
        )
        record = res.scalars().first()
        if not record:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired password reset link.",
            )
        if record.used_at is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This password reset link has already been used.",
            )
        if record.expires_at < now:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This password reset link has expired. Please request a new one.",
            )

        user_res = await db.execute(select(User).where(User.id == record.user_id))
        user = user_res.scalars().first()
        if not user or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unable to reset password for this account.",
            )

        user.hashed_password = get_password_hash(payload.new_password)
        record.used_at = now
        await db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.id != record.id,
            )
            .values(used_at=now)
        )
        await db.commit()
        return AuthActionResponse(
            message="Password has been reset successfully. You can now sign in."
        )

