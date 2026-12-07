import re
from datetime import UTC, datetime, timedelta
from typing import Literal

from email_validator import EmailNotValidError, validate_email
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_PHONE = re.compile(r"^\+?[0-9 ().-]{7,20}$")


def clean_text(value: str) -> str:
    return _CONTROL.sub("", value).strip()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LocationIn(Strict):
    method: Literal["device", "map_pin", "address_text", "unknown"]
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    accuracy_meters: float | None = Field(default=None, ge=0, le=100_000)
    address_text: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def check_method(self) -> "LocationIn":
        missing = self.latitude is None or self.longitude is None
        if self.method in ("device", "map_pin") and missing:
            raise ValueError("latitude and longitude are required for device or map pin locations")
        if self.method == "address_text" and not (self.address_text or "").strip():
            raise ValueError("address or intersection text is required")
        if self.method == "unknown":
            self.latitude = self.longitude = self.accuracy_meters = None
            self.address_text = None
        if self.address_text is not None:
            self.address_text = clean_text(self.address_text) or None
        return self


class ReporterIn(Strict):
    mode: Literal["anonymous", "contact"] = "anonymous"
    contact_type: Literal["email", "phone"] | None = None
    contact_value: str | None = Field(default=None, max_length=320)
    contact_consent: bool = False

    @model_validator(mode="after")
    def check_contact(self) -> "ReporterIn":
        if self.mode == "anonymous":
            if self.contact_value or self.contact_type:
                raise ValueError("anonymous reports must not include contact details")
            return self
        if not self.contact_type or not self.contact_value:
            raise ValueError("contact type and value are required when providing contact")
        if not self.contact_consent:
            raise ValueError("consent is required to store optional contact details")
        value = self.contact_value.strip()
        if self.contact_type == "email":
            try:
                # test_environment permits reserved demo domains such as example.test
                result = validate_email(value, check_deliverability=False, test_environment=True)
            except EmailNotValidError as exc:
                raise ValueError("enter a valid email address") from exc
            self.contact_value = result.normalized
        elif not _PHONE.match(value):
            raise ValueError("enter a valid phone number")
        else:
            self.contact_value = value
        return self


class ReportCreate(Strict):
    category_key: str | None = Field(default=None, max_length=64)
    help_me_classify: bool = False
    description: str = Field(min_length=15, max_length=2000)
    incident_time: datetime | None = None
    location: LocationIn
    reporter: ReporterIn = ReporterIn()
    privacy_notice_version: str = Field(max_length=32)
    acknowledged: bool
    immediate_danger: bool = False

    @field_validator("description")
    @classmethod
    def sanitize_description(cls, value: str) -> str:
        cleaned = clean_text(value)
        if len(cleaned) < 15:
            raise ValueError("description must be at least 15 characters")
        return cleaned

    @field_validator("incident_time")
    @classmethod
    def utc_incident_time(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("incident time must include a timezone offset")
        utc = value.astimezone(UTC)
        if utc > datetime.now(UTC) + timedelta(minutes=10):
            raise ValueError("incident time cannot be in the future")
        return utc

    @model_validator(mode="after")
    def check_category(self) -> "ReportCreate":
        if not self.category_key and not self.help_me_classify:
            raise ValueError("choose a category or select 'Help me classify'")
        return self


class ReportCreated(BaseModel):
    reference: str
    receipt_token: str
    upload_token: str
    upload_expires_at: datetime
    status: str
    max_evidence: int
    max_upload_bytes: int
    message: str


class Receipt(BaseModel):
    reference: str
    status: str
    received_at: datetime
    evidence_count: int
    message: str
    next_steps: list[str]


class LoginIn(Strict):
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=256)
    tenant: str | None = Field(default=None, max_length=64)


class CorrectionIn(Strict):
    category_key: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, min_length=15, max_length=2000)
    plate_text: str | None = Field(default=None, max_length=16)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    location_text: str | None = Field(default=None, max_length=300)
    reason: str | None = Field(default=None, max_length=1000)

    @field_validator("plate_text")
    @classmethod
    def plate_format(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normal = value.strip().upper()
        if normal in ("UNREADABLE", "UNCERTAIN"):
            return normal.lower()
        if not re.fullmatch(r"[A-Z0-9 -]{2,12}", normal):
            raise ValueError("plate text may only contain letters, digits, spaces or dashes")
        return normal

    @model_validator(mode="after")
    def coordinates_together(self) -> "CorrectionIn":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be corrected together")
        if self.description is not None:
            self.description = clean_text(self.description)
        return self


class ActionIn(Strict):
    action: Literal[
        "claim",
        "release",
        "accept_for_routing",
        "request_information",
        "mark_duplicate",
        "insufficient_evidence",
        "out_of_scope",
        "resolve",
        "close",
    ]
    reason: str | None = Field(default=None, max_length=2000)
    duplicate_of_reference: str | None = Field(default=None, max_length=32)


class AssignIn(Strict):
    team_id: str
    note: str | None = Field(default=None, max_length=1000)


class NotificationDraftIn(Strict):
    template_id: str


class DecisionIn(Strict):
    reason: str | None = Field(default=None, max_length=1000)


class SendIn(Strict):
    channel: Literal["sms", "email", "whatsapp", "letter"] = "email"
