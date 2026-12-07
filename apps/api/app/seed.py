"""Synthetic demo data. Every report, plate and location here is fictional.

Usage: uv run python -m app.seed [--reports N] [--no-images]
"""

import argparse
import asyncio
import io
import os
import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

from geoalchemy2.elements import WKTElement
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import storage
from .ai.service import analyze_report
from .audit import AuditActor, record
from .db import get_sessionmaker
from .defaults import (
    DEFAULT_CATEGORIES,
    DEFAULT_TENANT_CONFIG,
    PRIVACY_NOTICE_VERSION,
    SANDBOX_TEMPLATE_BODY,
)
from .evidence import process_upload
from .models import (
    Category,
    EvidenceAsset,
    NotificationTemplate,
    Report,
    ReporterContact,
    ReviewAction,
    RoleAssignment,
    Team,
    Tenant,
    User,
)
from .rbac import Role
from .security import encrypt_contact, hash_password, new_public_reference, token_digest
from .status import ReportStatus

DEMO_PASSWORD_ENV = "SEED_STAFF_PASSWORD"
DEFAULT_DEMO_PASSWORD = "RoadWatch-demo-2026!"
DEMO_DOMAIN = "demo.roadwatch.test"

STAFF: list[tuple[str, str, list[Role]]] = [
    ("reviewer", "Riley Reviewer (demo)", [Role.INTAKE_REVIEWER]),
    (
        "supervisor",
        "Sam Supervisor (demo)",
        [Role.MUNICIPAL_SUPERVISOR, Role.SENSITIVE_EVIDENCE_VIEWER, Role.CONTACT_VIEWER],
    ),
    ("supervisor2", "Sky Supervisor (demo)", [Role.MUNICIPAL_SUPERVISOR]),
    ("analyst", "Ari Analyst (demo)", [Role.ANALYTICS_VIEWER]),
    ("admin", "Alex Administrator (demo)", [Role.PLATFORM_ADMINISTRATOR]),
    ("auditor", "Avery Auditor (demo)", [Role.AUDITOR]),
]
TEAMS = [
    ("Parking Operations (demo)", "Curbside and parking program review."),
    ("Traffic Safety (demo)", "School zones and road safety programs."),
    ("Accessibility Programs (demo)", "Pedestrian and accessible route review."),
    ("Roads Maintenance (demo)", "Road infrastructure, signs and markings."),
]
# Synthetic hotspots: coordinates are arbitrary points used only to exercise the map.
HOTSPOTS = [
    (43.6525, -79.3830, "parking_obstruction", "Example Ave & Sample St (synthetic)"),
    (43.6612, -79.3955, "school_zone_safety", "Near Placeholder Public School (synthetic)"),
    (43.6440, -79.4010, "pedestrian_accessibility", "Demo Plaza crosswalk (synthetic)"),
    (43.6700, -79.3700, "road_infrastructure", "Fictional Rd overpass (synthetic)"),
    (43.6580, -79.4120, "cycling_micromobility", "Test Lane bike route (synthetic)"),
    (43.6475, -79.3720, "loading_goods_movement", "Mock Market loading zone (synthetic)"),
]
DESCRIPTIONS: dict[str, list[str]] = {
    "parking_obstruction": [
        "Vehicle parked in the no stopping area at the curb during the morning rush.",
        "Car double parked near the curb, traffic had to go around it.",
        "Parked vehicle blocking the curbside access aisle next to the entrance.",
    ],
    "school_zone_safety": [
        "Vehicles stopping in the school zone drop-off area beside the crossing guard.",
        "Car parked near the school crossing during dismissal time.",
    ],
    "pedestrian_accessibility": [
        "Vehicle on the sidewalk blocking the curb ramp; a wheelchair user went onto the road.",
        "Crosswalk blocked by a parked vehicle, pedestrians walked around it.",
    ],
    "road_infrastructure": [
        "Large pothole in the right lane and a faded lane marking near the overpass.",
        "Damaged sign at the corner, the marking is hard to see at night.",
    ],
    "cycling_micromobility": [
        "Delivery vehicle stopped in the bike lane, cyclists merged into traffic.",
        "Bike lane blocked by a parked car for most of the afternoon.",
    ],
    "loading_goods_movement": [
        "Truck idling in the loading zone outside permitted loading hours.",
        "Commercial vehicle in the delivery zone blocking the lane.",
    ],
    "emergency_access": [
        "Car parked beside the fire hydrant and partly in the fire route.",
    ],
    "other_unknown": [
        "Something unusual near the corner, not sure which category fits this concern.",
    ],
}
STATUS_PLAN = [
    ReportStatus.AWAITING_REVIEW,
    ReportStatus.AWAITING_REVIEW,
    ReportStatus.AWAITING_REVIEW,
    ReportStatus.IN_REVIEW,
    ReportStatus.ACCEPTED_FOR_ROUTING,
    ReportStatus.ASSIGNED,
    ReportStatus.RESOLVED,
    ReportStatus.DUPLICATE,
    ReportStatus.INSUFFICIENT_EVIDENCE,
    ReportStatus.OUT_OF_SCOPE,
    ReportStatus.CLOSED,
    ReportStatus.AWAITING_REVIEW,
]


@dataclass
class SeededTenant:
    tenant: Tenant
    users: dict[str, User]
    teams: list[Team]
    categories: dict[str, Category]
    template: NotificationTemplate


@lru_cache
def _password_hash(password: str) -> str:
    return hash_password(password)


def demo_password() -> str:
    return os.environ.get(DEMO_PASSWORD_ENV, DEFAULT_DEMO_PASSWORD)


async def seed_tenant(
    session: AsyncSession, slug: str, name: str, *, notifications_enabled: bool = True
) -> SeededTenant:
    tenant = Tenant(
        slug=slug,
        name=name,
        jurisdiction="Fictional demonstration jurisdiction",
        timezone="America/Toronto",
        config_json={**DEFAULT_TENANT_CONFIG, "notifications_enabled": notifications_enabled},
    )
    session.add(tenant)
    await session.flush()
    categories: dict[str, Category] = {}
    for index, item in enumerate(DEFAULT_CATEGORIES):
        category = Category(
            tenant_id=tenant.id,
            key=item["key"],
            label=item["label"],
            examples=item.get("examples", ""),
            municipal_use=item.get("municipal_use", ""),
            keywords=item.get("keywords", []),
            severity_guidance=item.get("severity_guidance", ""),
            sort_order=index * 10,
        )
        session.add(category)
        categories[category.key] = category
    teams = [Team(tenant_id=tenant.id, name=n, description=d) for n, d in TEAMS]
    session.add_all(teams)
    template = NotificationTemplate(
        tenant_id=tenant.id,
        key="educational_general",
        name="General educational reminder (neutral)",
        body=SANDBOX_TEMPLATE_BODY,
        approved=True,
    )
    session.add(template)
    users: dict[str, User] = {}
    password_hash = _password_hash(demo_password())
    domain = DEMO_DOMAIN if slug == "demo-municipality" else f"{slug}.roadwatch.test"
    for handle, display, roles in STAFF:
        user = User(
            tenant_id=tenant.id,
            email=f"{handle}@{domain}",
            display_name=display,
            password_hash=password_hash,
        )
        session.add(user)
        await session.flush()
        for role in roles:
            session.add(RoleAssignment(tenant_id=tenant.id, user_id=user.id, role=role))
        users[handle] = user
    await session.flush()
    return SeededTenant(tenant, users, teams, categories, template)


def synthetic_image(rng: random.Random, plate: str, size: tuple[int, int] = (960, 640)) -> bytes:
    width, height = size
    image = Image.new("RGB", size, (rng.randint(150, 190),) * 3)
    draw = ImageDraw.Draw(image)
    for _ in range(rng.randint(3, 7)):
        x0, w = rng.randint(0, width), rng.randint(60, 300)
        top = rng.randint(20, int(height * 0.4))
        shade = tuple(rng.randint(40, 250) for _ in range(3))
        draw.rectangle([x0, top, x0 + w, height * 0.55], fill=shade)
    draw.rectangle([0, height * 0.55, width, height], fill=(70, 70, 75))
    for x in range(0, width, 120):
        draw.rectangle([x, height * 0.76, x + 60, height * 0.78], fill=(230, 230, 230))
    color = tuple(rng.randint(30, 220) for _ in range(3))
    left = rng.randint(60, width // 2)
    draw.rounded_rectangle([left, height * 0.38, left + 360, height * 0.7], 30, fill=color)
    draw.rectangle([left + 120, height * 0.6, left + 240, height * 0.66], fill=(250, 250, 250))
    draw.text((left + 130, height * 0.61), plate, fill=(20, 20, 20))
    draw.text((20, 20), "SYNTHETIC DEMO IMAGE - NOT A REAL REPORT", fill=(180, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


async def seed_reports(
    session: AsyncSession, seeded: SeededTenant, count: int, *, images: bool, seed: int = 7
) -> list[Report]:
    rng = random.Random(seed)
    now = datetime.now(UTC)
    reviewer, supervisor = seeded.users["reviewer"], seeded.users["supervisor"]
    reports: list[Report] = []
    for index in range(count):
        scattered = index % 9 == 8
        if scattered:
            lat = 43.60 + rng.random() * 0.12
            lon = -79.48 + rng.random() * 0.16
            key = rng.choice(list(DESCRIPTIONS))
            place = None
        else:
            lat0, lon0, key, place = HOTSPOTS[index % len(HOTSPOTS)]
            lat, lon = lat0 + rng.uniform(-0.0015, 0.0015), lon0 + rng.uniform(-0.0015, 0.0015)
        unknown_location = index % 15 == 14
        received = now - timedelta(days=rng.uniform(0.2, 60), minutes=rng.randint(0, 600))
        report = Report(
            id=uuid.uuid4(),
            tenant_id=seeded.tenant.id,
            public_reference=new_public_reference(),
            receipt_token_hash=token_digest(uuid.uuid4().hex),
            category_id=None if index % 7 == 3 else seeded.categories[key].id,
            reporter_requested_classification=index % 7 == 3,
            description=rng.choice(DESCRIPTIONS[key]),
            incident_time=received - timedelta(minutes=rng.randint(5, 240)),
            location=None if unknown_location else WKTElement(f"POINT({lon} {lat})", srid=4326),
            latitude=None if unknown_location else lat,
            longitude=None if unknown_location else lon,
            location_method="unknown" if unknown_location else rng.choice(["device", "map_pin"]),
            location_text=place,
            location_accuracy_m=None if unknown_location else rng.choice([8.0, 15.0, 30.0]),
            status=ReportStatus.SCREENING,
            reporter_mode="contact" if index % 5 == 0 else "anonymous",
            privacy_notice_version=PRIVACY_NOTICE_VERSION,
            is_demo=True,
            received_at=received,
            updated_at=received,
        )
        session.add(report)
        await session.flush()
        if report.reporter_mode == "contact":
            session.add(
                ReporterContact(
                    tenant_id=seeded.tenant.id,
                    report_id=report.id,
                    contact_type="email",
                    encrypted_contact=encrypt_contact(f"reporter{index}@example.test"),
                    consent_purpose="Optional follow-up about this report (synthetic)",
                    consent_at=received,
                )
            )
        if images and index % 4 != 2:
            plate = f"SYN{rng.randint(100, 999)}"
            processed = process_upload(synthetic_image(rng, plate), "image/jpeg")
            asset_id = uuid.uuid4()
            base = f"{seeded.tenant.id}/{report.id}/{asset_id}"
            keys = (
                f"restricted/original/{base}.jpg",
                f"working/{base}.jpg",
                f"preview/{base}.jpg",
            )
            await storage.put_object(keys[0], processed.original, processed.mime_type)
            await storage.put_object(keys[1], processed.derivative, processed.mime_type)
            await storage.put_object(keys[2], processed.preview, "image/jpeg")
            session.add(
                EvidenceAsset(
                    id=asset_id,
                    tenant_id=seeded.tenant.id,
                    report_id=report.id,
                    original_key=keys[0],
                    derivative_key=keys[1],
                    preview_key=keys[2],
                    original_sha256=processed.original_sha256,
                    derivative_sha256=processed.derivative_sha256,
                    perceptual_hash=processed.perceptual_hash,
                    mime_type=processed.mime_type,
                    size_bytes=len(processed.original),
                    width=processed.width,
                    height=processed.height,
                    exif_stripped=True,
                    created_at=received,
                )
            )
            await session.flush()
        await record(
            session,
            AuditActor(tenant_id=seeded.tenant.id),
            "report.created",
            "report",
            report.id,
            {"seed": True},
        )
        await analyze_report(session, report, None, "seed")
        target = STATUS_PLAN[index % len(STATUS_PLAN)]
        if target != ReportStatus.AWAITING_REVIEW:
            reviewed = received + timedelta(hours=rng.uniform(2, 96))
            report.first_reviewed_at = min(reviewed, now)
            actor = (
                supervisor if target in (ReportStatus.ASSIGNED, ReportStatus.RESOLVED) else reviewer
            )
            session.add(
                ReviewAction(
                    tenant_id=seeded.tenant.id,
                    report_id=report.id,
                    actor_id=actor.id,
                    action="seed_disposition",
                    from_status=ReportStatus.AWAITING_REVIEW,
                    to_status=target,
                    reason="Synthetic seeded review decision",
                    created_at=report.first_reviewed_at,
                )
            )
            report.status = target
            if target == ReportStatus.DUPLICATE and reports:
                report.duplicate_of_id = reports[-1].id
            if target == ReportStatus.CLOSED:
                report.closed_reason = "Synthetic: closed after review"
        reports.append(report)
    return reports


async def main(report_count: int, images: bool) -> None:
    async with get_sessionmaker()() as session:
        existing = await session.scalar(select(Tenant).where(Tenant.slug == "demo-municipality"))
        if existing is not None:
            print(
                "Demo tenant already seeded; run `alembic downgrade base && alembic upgrade head`"
                " to start over."
            )
            return
        if images:
            await storage.ensure_bucket()
        demo = await seed_tenant(session, "demo-municipality", "Demo Municipality (fictional)")
        await seed_reports(session, demo, report_count, images=images)
        other = await seed_tenant(session, "other-demo-town", "Other Demo Town (fictional)")
        await seed_reports(session, other, 6, images=False, seed=99)
        await session.commit()
    print(
        f"Seeded {report_count} synthetic reports. Staff password: ${DEMO_PASSWORD_ENV} "
        "(default documented in README). DEMO DATA – NOT REAL MUNICIPAL REPORTS."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=int, default=72)
    parser.add_argument("--no-images", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.reports, not args.no_images))
