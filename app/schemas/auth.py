from pydantic import AliasChoices, BaseModel, Field

from app.schemas.user import UserRead


class RegisterRequest(BaseModel):
    """Self-registration payload (first registered user becomes admin; others become annotators)."""

    username: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    email: str = Field(min_length=5, max_length=255)
    display_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    cultural_background: str | None = Field(default=None, max_length=100)


class LoginRequest(BaseModel):
    """Credentials payload supporting username or email."""

    username_or_email: str = Field(
        min_length=2,
        max_length=255,
        validation_alias=AliasChoices("username_or_email", "username", "email"),
    )
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    """Password change payload for the currently authenticated user."""

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class AuthResponse(BaseModel):
    """Access token and user profile returned on login or registration."""

    access_token: str
    token_type: str = "bearer"
    user: UserRead
