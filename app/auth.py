"""Hash credentials, manage accounts, and authenticate bearer-token subjects."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, TypedDict
from uuid import UUID

import bcrypt
import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import EXAMPLE_SIGNING_KEY, MIN_SIGNING_KEY_CHARS, Settings, get_settings
from app.errors import ExternalServiceError, InvalidCredentialsError, UnauthorizedError
from app.repository import create_user, get_user, get_user_by_email
from app.schemas import AuthResponse, LoginRequest, SignupRequest, UserOut

logger = logging.getLogger(__name__)
_BCRYPT_ROUNDS = 12
_MAX_PASSWORD_BYTES = 72
# Match the verification cost of a real account even when the email is unknown.
_DUMMY_PASSWORD_HASH = "$2b$12$Qx.7JaP96b65PJJsoeVMRebIrULFNpxzxg8viFrJGIP4gBwaJoQ/y"
_bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")


class AccessClaims(TypedDict):
    """Carry the validated subject and lifetime of an access token."""

    sub: str
    iat: int
    exp: int


def _signing_key(settings: Settings) -> str:
    # Settings already refuse a weak key at startup. This guards values changed at runtime.
    key = settings.jwt_secret.get_secret_value()
    if key.strip() == EXAMPLE_SIGNING_KEY or len(key) < MIN_SIGNING_KEY_CHARS:
        logger.error("JWT_SECRET is too short or is the public example value")
        raise ExternalServiceError("Sign-in is temporarily unavailable.")
    return key


def hash_password(password: str) -> str:
    """Generate a salted bcrypt hash for a UTF-8 password."""

    encoded = password.encode("utf-8")
    if len(encoded) > _MAX_PASSWORD_BYTES:
        raise ValueError("Password must be at most 72 UTF-8 bytes.")
    return bcrypt.hashpw(encoded, bcrypt.gensalt(rounds=_BCRYPT_ROUNDS)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password against its bcrypt hash, always running exactly one bcrypt check.

    A password over bcrypt's 72-byte limit can never match, but it is still checked against
    the dummy hash so that the response time does not depend on the password's length.
    """

    encoded = password.encode("utf-8")
    acceptable = len(encoded) <= _MAX_PASSWORD_BYTES
    try:
        matched = bcrypt.checkpw(
            encoded[:_MAX_PASSWORD_BYTES],
            (password_hash if acceptable else _DUMMY_PASSWORD_HASH).encode("ascii"),
        )
    except ValueError:
        return False
    return acceptable and matched


def create_access_token(user_id: UUID | str) -> str:
    """Sign a short-lived bearer token for a user."""

    settings = get_settings()
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(user_id),
            "iat": now,
            "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
        },
        _signing_key(settings),
        algorithm=settings.jwt_algorithm,
    )


def decode_token(token: str) -> AccessClaims:
    """Verify the signature, required claims, expiration, and UUID subject."""

    settings = get_settings()
    try:
        claims = jwt.decode(
            token,
            _signing_key(settings),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "iat", "exp"]},
        )
        if type(claims["iat"]) is not int or type(claims["exp"]) is not int:
            raise ValueError("JWT timestamps must be integer seconds.")
        return {"sub": str(UUID(claims["sub"])), "iat": claims["iat"], "exp": claims["exp"]}
    except (jwt.InvalidTokenError, ValueError, TypeError, ExternalServiceError):
        raise UnauthorizedError() from None


async def get_owner_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    """Resolve the current request's owner from a verified bearer token."""

    if credentials is None:
        raise UnauthorizedError()
    return decode_token(credentials.credentials)["sub"]


async def register_user(session: AsyncSession, request: SignupRequest) -> AuthResponse:
    """Hash the password off the event loop and create a new account."""

    _signing_key(get_settings())
    password_hash = await asyncio.to_thread(hash_password, request.password.get_secret_value())
    user = await create_user(session, request.email, password_hash)
    return AuthResponse(
        access_token=create_access_token(user.id), user=UserOut.model_validate(user)
    )


async def login_user(session: AsyncSession, request: LoginRequest) -> AuthResponse:
    """Verify credentials without disclosing whether the email is registered."""

    _signing_key(get_settings())
    email = request.email.strip().lower()
    user = (
        await get_user_by_email(session, email)
        if len(email) <= 254 and "\x00" not in email
        else None
    )
    valid = await asyncio.to_thread(
        verify_password,
        request.password.get_secret_value(),
        user.password_hash if user is not None else _DUMMY_PASSWORD_HASH,
    )
    if user is None or not valid:
        raise InvalidCredentialsError()
    return AuthResponse(
        access_token=create_access_token(user.id), user=UserOut.model_validate(user)
    )


async def current_user(session: AsyncSession, owner_id: str) -> UserOut:
    """Return the user profile for an authenticated owner."""

    user = await get_user(session, UUID(owner_id))
    if user is None:
        raise UnauthorizedError()
    return UserOut.model_validate(user)
