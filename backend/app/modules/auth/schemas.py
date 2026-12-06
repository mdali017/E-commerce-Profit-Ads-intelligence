from typing import Optional
from pydantic import BaseModel, EmailStr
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

