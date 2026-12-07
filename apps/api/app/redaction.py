import re
from typing import Any

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: Any) -> Any:
    """Neutralize spreadsheet formula injection in exported text cells."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


SENSITIVE_KEYS = frozenset(
    {
        "plate",
        "plate_text",
        "plate_candidates",
        "reviewed_plate_text",
        "contact",
        "contact_value",
        "email",
        "phone",
        "description",
        "signed_url",
        "url",
        "original_url",
        "derivative_url",
        "receipt_token",
        "upload_token",
        "password",
        "access_token",
        "refresh_token",
        "latitude",
        "longitude",
    }
)
_SIGNED_URL = re.compile(r"https?://\S*(X-Amz-Signature|Signature=|X-Amz-Credential)\S*", re.I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<![\w-])\+?\d[\d\s().-]{7,}\d(?![\w-])")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ][\d:.]+)?(Z|[+-]\d{2}:?\d{2})?$")
REDACTED = "[redacted]"


def redact_text(value: str) -> str:
    if _UUID.match(value) or _ISO_DATE.match(value):
        return value
    value = _SIGNED_URL.sub("[redacted-signed-url]", value)
    value = _EMAIL.sub("[redacted-email]", value)
    return _PHONE.sub("[redacted-phone]", value)


def redact(value: Any) -> Any:
    """Recursively remove plate text, contact data, descriptions and signed URLs."""
    if isinstance(value, dict):
        return {
            key: (REDACTED if key.lower() in SENSITIVE_KEYS else redact(item))
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
