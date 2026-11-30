"""Request and response schemas for login, users and memberships."""
from pydantic import BaseModel, Field

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+$"


class LoginIn(BaseModel):
    email: str | None = Field(default=None, max_length=254, pattern=EMAIL_PATTERN,
                              description="Account email. Omit to sign in as the bootstrap operator.")
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    id: str
    email: str
    display_name: str
    role: str
    is_active: bool
    created_at: str | None
    last_login_at: str | None


class LoginOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: str
    user: UserOut


class UserIn(BaseModel):
    email: str = Field(max_length=254, pattern=EMAIL_PATTERN)
    password: str = Field(min_length=12, max_length=256)
    display_name: str = Field(default="", max_length=120)
    role: str = Field(default="viewer", pattern="^(viewer|maintainer|admin|owner)$")


class UserPatch(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    role: str | None = Field(default=None, pattern="^(viewer|maintainer|admin|owner)$")
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)


class MembershipIn(BaseModel):
    role: str = Field(pattern="^(viewer|maintainer|admin|owner)$")


class MembershipOut(BaseModel):
    project_id: str
    user_id: str
    role: str


class LogoutOut(BaseModel):
    logged_out: bool
