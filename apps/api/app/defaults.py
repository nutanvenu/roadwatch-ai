from typing import Any

PRIVACY_NOTICE_VERSION = "v1.0"

PRIVACY_NOTICE = (
    "You can submit without providing your identity. Your report, photos, location and time "
    "may still contain personal information about you or other people (for example licence "
    "plates, faces or image metadata). We remove image metadata from working copies and keep "
    "originals in restricted storage. Authorized staff review reports; AI tools only make "
    "suggestions. Submitting a report does not mean an issue is verified or that any action "
    "will be taken. Records may be retained under the municipality's policies."
)

EMERGENCY_NOTICE = (
    "This service is not monitored for emergencies. If anyone is in immediate danger, call 911 now."
)

DEFAULT_TENANT_CONFIG: dict[str, Any] = {
    "privacy_notice_version": PRIVACY_NOTICE_VERSION,
    "privacy_notice": PRIVACY_NOTICE,
    "retention_days": 30,
    "min_cell_size": 5,
    "map_grid_degrees": 0.01,
    "ai_priority_threshold": 0.7,
    "notifications_enabled": False,
    "require_accept_reason": False,
}

# PRD section 6.1 initial categories.
DEFAULT_CATEGORIES: list[dict[str, Any]] = [
    {
        "key": "parking_obstruction",
        "label": "Parking / curbside obstruction",
        "examples": "Reported blocked curb, loading zone, access aisle, no-stopping area.",
        "municipal_use": "Review curbside management and recurring obstruction locations.",
        "keywords": ["parked", "parking", "curb", "curbside", "no stopping", "double parked"],
    },
    {
        "key": "pedestrian_accessibility",
        "label": "Pedestrian accessibility",
        "examples": "Blocked sidewalk, curb ramp, crossing obstruction.",
        "municipal_use": "Prioritize accessibility inspections and maintenance.",
        "keywords": ["sidewalk", "crosswalk", "ramp", "pedestrian", "wheelchair", "crossing"],
    },
    {
        "key": "school_zone_safety",
        "label": "School-zone safety",
        "examples": "Reported unsafe stopping, crossing obstruction, visibility concern.",
        "municipal_use": "Inform safety review around arrival/dismissal periods.",
        "keywords": ["school", "students", "children", "crossing guard", "drop off", "bus"],
    },
    {
        "key": "emergency_access",
        "label": "Emergency access",
        "examples": "Reported obstruction near hydrant, fire route or emergency access point.",
        "municipal_use": "Flag for prompt authorized review; not emergency dispatch.",
        "keywords": ["hydrant", "fire", "route", "ambulance", "emergency"],
    },
    {
        "key": "road_infrastructure",
        "label": "Road infrastructure",
        "examples": "Pothole, damaged sign, faded marking, signal concern.",
        "municipal_use": "Route to inspection/maintenance teams.",
        "keywords": ["pothole", "sign", "signal", "marking", "faded", "damaged", "streetlight"],
    },
    {
        "key": "cycling_micromobility",
        "label": "Cycling / micromobility",
        "examples": "Blocked cycle lane, reported hazard.",
        "municipal_use": "Identify recurring route concerns.",
        "keywords": ["bike", "cycle", "cyclist", "bicycle", "scooter", "lane"],
    },
    {
        "key": "loading_goods_movement",
        "label": "Loading / goods movement",
        "examples": "Delivery conflict, loading-zone obstruction.",
        "municipal_use": "Analyze curbside demand and time patterns.",
        "keywords": ["delivery", "loading", "truck", "courier", "van"],
    },
    {
        "key": "other_unknown",
        "label": "Other / unknown",
        "examples": "Issue not represented by configured categories.",
        "municipal_use": "Review and refine taxonomy.",
        "keywords": [],
    },
]

SANDBOX_TEMPLATE_BODY = (
    "{municipality_name} – Educational Information (SANDBOX – NOT SENT): A road-use concern "
    "was reported in the category '{category_label}' {general_area}. Please review applicable "
    "parking and road-use requirements and take care not to obstruct pedestrian access or "
    "emergency routes. This is an educational message only and is not a penalty or finding "
    "that a violation occurred."
)

RECIPIENT_PLACEHOLDER = (
    "[RECIPIENT NOT CONFIGURED – requires a municipality-authorized, lawful recipient source]"
)
