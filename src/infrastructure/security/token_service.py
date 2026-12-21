import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt

from config.auth_config import AuthSettings
from src.application.exceptions.auth_exceptions import (
    AuthenticationError,
    TokenExpiredError,
)

ACCESS = "access"
REFRESH = "refresh"


@dataclass(frozen=True)
class TokenClaims:
    sub: str  # user id
    jti: str  # unique id of this token
    fid: str  # token family: one per login; refresh rotation keeps it
    type: str  # "access" | "refresh"
    exp: datetime
    iat: datetime

    @property
    def seconds_left(self) -> int:
        return max(1, int((self.exp - datetime.now(timezone.utc)).total_seconds()))


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    access_expires_in: int  # seconds
    access: TokenClaims
    refresh: TokenClaims


class TokenService:
    """Creates and verifies signed JWTs. Tokens carry only identity, never the role:
    the role is read from the database on every request."""

    def __init__(self, settings: AuthSettings):
        self._secret = settings.jwt_secret
        self._algorithm = settings.jwt_algorithm
        self._access_ttl = timedelta(minutes=settings.access_token_minutes)
        self._refresh_ttl = timedelta(days=settings.refresh_token_days)

    def _encode(self, user_id: str, family_id: str, token_type: str, ttl: timedelta):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        claims = TokenClaims(
            sub=user_id,
            jti=str(uuid.uuid4()),
            fid=family_id,
            type=token_type,
            iat=now,
            exp=now + ttl,
        )
        token = jwt.encode(
            {
                "sub": claims.sub,
                "jti": claims.jti,
                "fid": claims.fid,
                "type": claims.type,
                "iat": int(claims.iat.timestamp()),
                "exp": int(claims.exp.timestamp()),
            },
            self._secret,
            algorithm=self._algorithm,
        )
        return token, claims

    def issue_pair(self, user_id: str, family_id: Optional[str] = None) -> TokenPair:
        """New access + refresh pair. A fresh login starts a new family."""
        family_id = family_id or str(uuid.uuid4())
        access, access_claims = self._encode(user_id, family_id, ACCESS, self._access_ttl)
        refresh, refresh_claims = self._encode(
            user_id, family_id, REFRESH, self._refresh_ttl
        )
        return TokenPair(
            access_token=access,
            refresh_token=refresh,
            access_expires_in=int(self._access_ttl.total_seconds()),
            access=access_claims,
            refresh=refresh_claims,
        )

    def decode(self, token: str, expected_type: str) -> TokenClaims:
        """Verify signature, expiry and token type. Raises AuthenticationError."""
        try:
            payload = jwt.decode(
                token,
                self._secret,
                algorithms=[self._algorithm],  # pinned: never trust the header's alg
                options={"require": ["exp", "iat", "sub", "jti"]},
            )
        except jwt.ExpiredSignatureError:
            raise TokenExpiredError()
        except jwt.InvalidTokenError:
            raise AuthenticationError("Invalid authentication token")

        if payload.get("type") != expected_type or not payload.get("fid"):
            raise AuthenticationError("Invalid authentication token")
        return TokenClaims(
            sub=str(payload["sub"]),
            jti=str(payload["jti"]),
            fid=str(payload["fid"]),
            type=payload["type"],
            exp=datetime.fromtimestamp(payload["exp"], tz=timezone.utc),
            iat=datetime.fromtimestamp(payload["iat"], tz=timezone.utc),
        )
