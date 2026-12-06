from typing import Optional
from pydantic import BaseModel, EmailStr, Field
from datetime import datetime


class UserBase(BaseModel):
    email: EmailStr
    full_name: Optional[str] = None
    phone_number: Optional[str] = None


class UserCreate(UserBase):
    password: str


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserProfileUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=120)
    phone_number: Optional[str] = Field(default=None, max_length=50)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ForgotPasswordResponse(BaseModel):
    status: str = "ok"
    message: str
    dev_reset_token: Optional[str] = None
    dev_reset_url: Optional[str] = None


class ResetPasswordVerifyResponse(BaseModel):
    valid: bool
    email_hint: Optional[str] = None
    reason: Optional[str] = None


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=10)
    new_password: str = Field(..., min_length=8, max_length=128)


class AuthActionResponse(BaseModel):
    status: str = "ok"
    message: str


class ImpersonationContextSchema(BaseModel):
    active: bool = True
    tenant_id: str
    tenant_name: Optional[str] = None
    read_only: bool = True
    impersonated_by: str


class UserResponse(UserBase):
    id: str
    is_active: bool
    is_superuser: bool = False
    created_at: datetime

    class Config:
        from_attributes = True


class AuthMeResponse(UserResponse):
    impersonation: Optional[ImpersonationContextSchema] = None


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
    active_tenant_id: Optional[str] = None

