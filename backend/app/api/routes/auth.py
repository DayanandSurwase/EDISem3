from fastapi import APIRouter, status

from app.api.dependencies import CurrentUser
from app.schemas.auth import AuthResponse, LoginRequest, SignUpRequest, UserProfile
from app.services.auth import AuthService


router = APIRouter()
service = AuthService()


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def sign_up(payload: SignUpRequest) -> AuthResponse:
    return service.sign_up(payload)


@router.post("/login", response_model=AuthResponse)
def sign_in(payload: LoginRequest) -> AuthResponse:
    return service.sign_in(payload)


@router.get("/me", response_model=UserProfile)
def get_me(user: CurrentUser) -> UserProfile:
    return UserProfile(**user)
