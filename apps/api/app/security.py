import base64
import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .config import get_settings

_hasher = PasswordHasher()
_REFERENCE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def token_digest(token: str) -> str:
    """Keyed digest used to store bearer-like secrets (receipt/upload/refresh tokens)."""
    key = get_settings().auth_secret.encode()
    return hmac.new(key, token.encode(), hashlib.sha256).hexdigest()


def new_secret_token() -> str:
    return secrets.token_urlsafe(32)


def new_public_reference() -> str:
    body = "".join(secrets.choice(_REFERENCE_ALPHABET) for _ in range(12))
    return f"RW-{body[:4]}-{body[4:8]}-{body[8:]}"


def create_access_token(user_id: uuid.UUID, tenant_id: uuid.UUID, session_id: uuid.UUID) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "tid": str(tenant_id),
        "sid": str(session_id),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.access_token_minutes)).timestamp()),
        "iss": "roadwatch-api",
        "aud": "roadwatch-staff",
    }
    return jwt.encode(payload, settings.auth_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, Any]:
    decoded: dict[str, Any] = jwt.decode(
        token,
        get_settings().auth_secret,
        algorithms=["HS256"],
        audience="roadwatch-staff",
        issuer="roadwatch-api",
        options={"require": ["exp", "sub", "tid", "sid"]},
    )
    return decoded


def _contact_fernet() -> Fernet:
    settings = get_settings()
    if settings.contact_encryption_key:
        return Fernet(settings.contact_encryption_key.encode())
    derived = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=b"roadwatch-contact", info=b"contact-v1"
    ).derive(settings.auth_secret.encode())
    return Fernet(base64.urlsafe_b64encode(derived))


def encrypt_contact(value: str) -> str:
    return _contact_fernet().encrypt(value.encode()).decode()


def decrypt_contact(value: str) -> str:
    return _contact_fernet().decrypt(value.encode()).decode()


def anonymised_client_key(raw: str) -> str:
    """Rate-limit key derived from client address; the address itself is never stored."""
    return token_digest(f"client:{raw}")[:24]
