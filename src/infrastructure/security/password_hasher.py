import asyncio

import bcrypt

from src.interface.utilities.validators import BCRYPT_MAX_BYTES

# A valid bcrypt hash of a random value: verified against when the email is unknown,
# so "no such user" costs the same time as "wrong password".
_DUMMY_HASH = bcrypt.hashpw(b"timing-equalizer", bcrypt.gensalt(rounds=12)).decode()


class PasswordHasher:
    """bcrypt hashing. bcrypt is CPU-bound, so calls run in a worker thread."""

    def __init__(self, rounds: int = 12):
        self._rounds = rounds

    def _hash(self, password: str) -> str:
        data = password.encode("utf-8")
        if len(data) > BCRYPT_MAX_BYTES:
            raise ValueError(f"Password longer than {BCRYPT_MAX_BYTES} bytes")
        return bcrypt.hashpw(data, bcrypt.gensalt(rounds=self._rounds)).decode()

    @staticmethod
    def _verify(password: str, password_hash: str) -> bool:
        data = password.encode("utf-8")
        if len(data) > BCRYPT_MAX_BYTES:
            return False
        try:
            return bcrypt.checkpw(data, password_hash.encode("utf-8"))
        except ValueError:  # malformed or locked ('!') hash
            return False

    async def hash(self, password: str) -> str:
        return await asyncio.to_thread(self._hash, password)

    async def verify(self, password: str, password_hash: str) -> bool:
        return await asyncio.to_thread(self._verify, password, password_hash)

    async def verify_dummy(self, password: str) -> None:
        """Burn the same time as a real check (used when the user does not exist)."""
        await asyncio.to_thread(self._verify, password, _DUMMY_HASH)
