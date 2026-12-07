# RoadWatch AI (prototype)

> **DEMO DATA – NOT REAL MUNICIPAL REPORTS.** RoadWatch AI is a web-first prototype for evaluation with synthetic data.
> It is not an official municipal service, is not authorized by any municipality (including the City of Vaughan),
> makes no claim of technology-readiness level, production readiness or legal/privacy compliance, and is not a
> substitute for 911 or existing municipal channels.

Residents report non-emergency road-safety and curbside concerns (anonymous by default). Municipal staff review each report
with **advisory** AI suggestions, record human decisions, route work to teams, view privacy-protected aggregate analytics,
and exercise a notification workflow that is **sandbox-only** (nothing is ever delivered).

## Architecture

```
apps/web  (React 18 + TypeScript + Vite + Tailwind)
  ├─ /                public intake wizard (mobile-first), /receipt, /status
  └─ /staff/*         staff portal: dashboard, queue, case detail, map, analytics, sandbox, admin, audit log
        │  /api proxy (Vite dev server → 127.0.0.1:8100)
apps/api  (FastAPI + SQLAlchemy 2 async + Alembic, Python 3.13, uv)
  ├─ app/api/public.py          rate-limited public intake, evidence upload, receipt
  ├─ app/api/auth.py            login (Argon2id), short-lived JWT + rotating refresh cookie (CSRF header)
  ├─ app/api/staff.py           queue, detail, corrections, review actions, assignment, AI re-run
  ├─ app/api/analytics.py       aggregate-only analytics with small-cell suppression + spatial generalization
  ├─ app/api/notifications.py   sandbox state machine; real sends always rejected
  ├─ app/api/admin.py           users/roles, categories, teams, templates, tenant settings, audit log
  ├─ app/ai/                    provider interface + deterministic mock provider (OCR-like, classification, quality, duplicates)
  ├─ app/evidence.py            MIME + signature + Pillow validation, EXIF stripping, blurred previews
  └─ app/audit.py               append-only, hash-chained, redacted audit events
PostgreSQL 16 + PostGIS 3.4      tenant-scoped tables, UUID keys, geography points
MinIO (S3 API)                   private bucket; short-lived presigned URLs only
```

Key design rules:

- Every table carries `tenant_id`; all queries are tenant-scoped. Public references are random (`RW-XXXX-XXXX-XXXX`), never sequential.
- Reporter contact lives in a separate `reporter_contacts` table, encrypted, readable only with the `contact_viewer` scope; each read is audited.
- Original evidence, exact coordinates and plate-like text need the separate `sensitive_evidence_viewer` scope; each sensitive read is audited.
- AI output is stored with provider, model, prompt/taxonomy versions, timestamp and confidence. It never changes report status; confidence only raises review priority.
- Analytics never return plate text, contact data, descriptions or exact points; cells below the tenant threshold (minimum 5) are suppressed, including complementary suppression of totals.
- `FEATURE_REAL_NOTIFICATIONS` must be `false` (startup refuses otherwise), and the send endpoint rejects real delivery unconditionally, even if the setting is changed at runtime.

## Run locally

Prerequisites: Docker, [uv](https://docs.astral.sh/uv/), Node 20+, pnpm 9.

```bash
# 1. Infrastructure (PostGIS on 127.0.0.1:5433, MinIO on 127.0.0.1:9100, console 9101)
docker compose up -d

# 2. API
cd apps/api
uv sync --extra dev
uv run alembic upgrade head
uv run python -m app.seed            # synthetic tenant, staff accounts, ~72 demo reports with synthetic images
uv run uvicorn app.main:app --host 127.0.0.1 --port 8100 --reload

# 3. Web (new terminal, repo root)
pnpm install
pnpm dev:web                         # http://127.0.0.1:5173  (staff portal: /staff/login)
```

To reset demo data: `uv run alembic downgrade base && uv run alembic upgrade head && uv run python -m app.seed`.
API docs (OpenAPI) are served at http://127.0.0.1:8100/api/docs.

## Demo accounts (synthetic)

All seeded accounts use the synthetic password `RoadWatch-demo-2026!` (override with `SEED_STAFF_PASSWORD` before seeding).
The login page offers one-click fill buttons for these accounts in demo mode.

| Email | Roles |
| --- | --- |
| reviewer@demo.roadwatch.test | intake_reviewer |
| supervisor@demo.roadwatch.test | municipal_supervisor + sensitive_evidence_viewer + contact_viewer |
| supervisor2@demo.roadwatch.test | municipal_supervisor (second approver for separation of duties) |
| analyst@demo.roadwatch.test | analytics_viewer |
| admin@demo.roadwatch.test | platform_administrator |
| auditor@demo.roadwatch.test | auditor (read-only) |

A second synthetic tenant (`other-demo-town`) is seeded to demonstrate tenant isolation.

## Environment variables (`apps/api/.env`, see `apps/api/.env.example`)

| Variable | Default | Notes |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+asyncpg://roadwatch:roadwatch@localhost:5433/roadwatch` | PostGIS database |
| `OBJECT_STORAGE_ENDPOINT` | `http://localhost:9100` | S3-compatible endpoint (MinIO) |
| `OBJECT_STORAGE_PUBLIC_ENDPOINT` | unset | Host used when signing URLs for browsers, if different |
| `OBJECT_STORAGE_BUCKET` | `roadwatch-evidence` | Private bucket, created on demand |
| `OBJECT_STORAGE_ACCESS_KEY` / `OBJECT_STORAGE_SECRET_KEY` | local MinIO defaults | Change outside local dev |
| `SIGNED_URL_SECONDS` | `120` | 10–900 seconds |
| `AUTH_SECRET` | insecure dev default | Required (32+ chars) when `ENVIRONMENT=production` |
| `CONTACT_ENCRYPTION_KEY` | derived from `AUTH_SECRET` | Fernet key for reporter contacts |
| `AI_PROVIDER` / `OCR_PROVIDER` | `mock` | Only the deterministic mock provider ships |
| `MAP_TILE_URL` | OpenStreetMap tiles | Leaflet tile template |
| `TENANT_ID_DEFAULT` | `demo-municipality` | Tenant slug used by the public intake |
| `FEATURE_REAL_NOTIFICATIONS` | `false` | Must stay `false`; real sends are rejected regardless |
| `DEMO_MODE` | `true` | Shows the persistent demo banner and seeded-data labels |
| `MAX_UPLOAD_BYTES` / `MAX_EVIDENCE_PER_REPORT` | `10485760` / `5` | Upload limits (JPEG, PNG, WebP) |
| `RATE_LIMIT_ENABLED` | `true` | Public intake/upload/receipt and login rate limits |
| `CORS_ORIGINS` | localhost:5173 | Comma-separated |

## Tests and checks

```bash
# API (needs docker compose infrastructure; tests create and drop a separate roadwatch_test database)
cd apps/api
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest

# Web (repo root)
pnpm lint && pnpm typecheck && pnpm test && pnpm build

# End-to-end (API running on :8100 with seeded data; Playwright starts the Vite dev server if needed)
pnpm --filter @roadwatch/web exec playwright install chromium
pnpm e2e
```

Coverage highlights: RBAC matrix and auditor read-only, role-escalation denial, tenant isolation, status machine and
required reasons, small-cell and complementary suppression, notification no-send enforcement (including runtime flag
mutation) and separation of duties, spoofed MIME / oversized upload / EXIF stripping, XSS and SQL-injection inertness,
audit redaction of plate text, contact data and signed URLs, append-only audit chain, refresh rotation. The Playwright
suite runs the Appendix C flow: anonymous report → AI suggestion → human review → sandbox notification → aggregate dashboard.

## Functional requirements status

| ID | Requirement | Priority | Status |
| --- | --- | --- | --- |
| FR-001 | Public intake without registration | Must | Implemented |
| FR-002 | Anonymous option (identity fields blank) | Must | Implemented (default) |
| FR-003 | Optional contact, opt-in, stored separately | Must | Implemented (encrypted `reporter_contacts`) |
| FR-004 | Notice and consent before submission | Must | Implemented (versioned acknowledgement) |
| FR-005 | Configurable categories | Must | Implemented (admin) |
| FR-006 | Description with limits and sanitization | Must | Implemented (15–2,000 chars, rendered as text) |
| FR-007 | Evidence upload (JPEG, PNG, WebP; size/count limits) | Must | Implemented |
| FR-008 | Image safety (MIME + signature, EXIF stripped, originals restricted) | Must | Implemented |
| FR-009 | Location: map pin, device location, address text, unknown | Must | Implemented |
| FR-010 | Non-sequential reference ID | Must | Implemented |
| FR-011 | "Received – awaiting review" receipt, no implied verification | Must | Implemented |
| FR-012 | AI OCR candidates, advisory only | Should | Implemented (synthetic mock OCR) |
| FR-013 | AI category suggestion with confidence and rationale | Should | Implemented (mock) |
| FR-014 | Duplicate candidates, no auto-delete | Should | Implemented |
| FR-015 | Reviewer queue with filters and sorting | Must | Implemented |
| FR-016 | Case detail with AI provenance and audit events | Must | Implemented |
| FR-017 | Human correction of AI outputs with history | Must | Implemented |
| FR-018 | Dispositions (accept, request info, duplicate, reject reasons, close) | Must | Implemented |
| FR-019 | Assignment to teams | Must | Implemented |
| FR-020 | Notification sandbox preview, real sending disabled | Must | Implemented |
| FR-021 | Notification approval by supervisor | Must | Implemented (sandbox; separation of duties) |
| FR-022 | Audit trail for sensitive reads and decisions | Must | Implemented |
| FR-023 | Analytics dashboard with filters and privacy thresholds | Must | Implemented |
| FR-024 | Aggregate CSV export | Should | Implemented (permission-gated, audited) |
| FR-025 | Configurable retention | Must | Partial – retention setting is stored per tenant; automated deletion jobs are not implemented (blocked: needs approved retention policy) |
| FR-026 | Admin console | Should | Implemented |
| FR-027 | Emergency guidance to 911, no dispatch | Must | Implemented |
| FR-028 | Accessibility (keyboard, labels, focus, WCAG 2.2 AA target) | Must | Implemented to target; no formal audit performed |
| FR-029 | Audit export with integrity checks | Should | Implemented (CSV + hash-chain verify) |
| FR-030 | Tenant isolation | Must | Implemented |

## Limitations

- Synthetic data only. Do not upload real photos, plates or personal information.
- AI and OCR are a deterministic mock provider; no real model or external API is called. Plate-like candidates are synthetic.
- Notifications are simulated only. There is no delivery integration, no vehicle-owner lookup and no plate-based messaging.
- Staff authentication is email/password with lockout; MFA/SSO are not implemented.
- Rate limiting is in-process (single instance). Retention deletion, malware scanning and face/plate blurring with real detectors are not implemented (previews are fully blurred instead).
- Accessibility follows WCAG 2.2 AA practices but has not been independently audited.
- No claims of technology-readiness level, production readiness, municipal authorization or legal/privacy compliance are made.
