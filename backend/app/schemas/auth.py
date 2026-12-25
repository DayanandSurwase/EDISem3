from pydantic import BaseModel, EmailStr, Field, field_validator


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)


class SignUpRequest(LoginRequest):
    name: str = Field(min_length=1, max_length=120)
    organization: str = Field(default="", max_length=160)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Name cannot be blank.")
        return normalized


class UserProfile(BaseModel):
    id: str
    name: str
    email: str
    organization: str


class AuthResponse(BaseModel):
    accessToken: str
    tokenType: str = "bearer"
    expiresIn: int
    user: UserProfile
