export interface FieldError {
  field: string;
  message: string;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  request_id: string | null;
  field_errors: FieldError[];
}

export interface PublicConfig {
  tenant: { slug: string; name: string };
  demo_mode: boolean;
  privacy_notice: string;
  privacy_notice_version: string;
  emergency_notice: string;
  anonymity_statement: string;
  max_evidence: number;
  max_upload_bytes: number;
  accepted_types: string[];
  map_tile_url: string;
  map_attribution: string;
  timezone: string;
}

export interface PublicCategory {
  key: string;
  label: string;
  examples: string;
  parent_key: string | null;
}

export type LocationMethod = "device" | "map_pin" | "address_text" | "unknown";

export interface ReportCreated {
  reference: string;
  receipt_token: string;
  upload_token: string;
  upload_expires_at: string;
  status: string;
  max_evidence: number;
  max_upload_bytes: number;
  message: string;
}

export interface Receipt {
  reference: string;
  status: string;
  received_at: string;
  evidence_count: number;
  message: string;
  next_steps: string[];
}

export interface Tenant {
  id: string;
  slug: string;
  name: string;
}

export interface StaffUser {
  id: string;
  email: string;
  display_name: string;
  tenant: Tenant;
  roles: string[];
  permissions: string[];
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: StaffUser;
}

export interface CategoryRef {
  key: string;
  label: string;
}

export interface TeamRef {
  id: string;
  name: string;
}

export interface ReportSummary {
  id: string;
  reference: string;
  received_at: string;
  status: string;
  category: CategoryRef | null;
  ai_suggestion: { category: string | null; confidence: number | null } | null;
  evidence_count: number;
  has_location: boolean;
  duplicate_flag: boolean;
  priority: string;
  assigned_team: TeamRef | null;
  is_demo: boolean;
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
  limit: number;
}

export interface EvidenceItem {
  id: string;
  mime_type: string;
  size_bytes: number;
  width: number | null;
  height: number | null;
  metadata_removed: boolean;
  original_sha256: string;
  preview_url: string;
  preview_kind: string;
  derivative_url?: string;
  original_url?: string;
}

export interface PlateCandidate {
  text: string;
  confidence: number;
  synthetic?: boolean;
  bbox?: number[];
}

export interface DuplicateCandidate {
  report_id: string;
  public_reference: string;
  similarity: number;
  signals: string[];
}

export interface AnalysisOutput {
  classification: {
    category: string | null;
    confidence: number;
    rationale: string;
    uncertainty_flags: string[];
  };
  evidence_quality: {
    flags: string[];
    image_usable: boolean;
    location_present: boolean;
    description_sufficient: boolean;
  };
  plate_candidates: PlateCandidate[];
  duplicate_candidates: DuplicateCandidate[];
  human_review_required: boolean;
  advisory_only: boolean;
  model_provider: string;
  model_version: string;
  prompt_version: string;
}

export interface Analysis {
  id: string;
  created_at: string;
  provider: string;
  model_name: string;
  model_version: string;
  prompt_version: string;
  confidence: number;
  output: AnalysisOutput;
  label: string;
}

export interface ReviewActionItem {
  id: string;
  action: string;
  field: string | null;
  old_value: unknown;
  new_value: unknown;
  from_status: string | null;
  to_status: string | null;
  reason: string | null;
  actor_id: string | null;
  created_at: string;
}

export interface AuditEventItem {
  id: string;
  tenant_id: string;
  actor_id: string | null;
  actor_roles: string[];
  action: string;
  resource_type: string;
  resource_id: string | null;
  request_id: string | null;
  metadata: Record<string, unknown>;
  occurred_at: string;
  prev_hash?: string;
  hash?: string;
  seq?: number;
}

export interface SimulatedLog {
  id: string;
  outcome: string;
  message: string;
  simulated_at: string;
  simulated_by: string | null;
}

export interface NotificationItem {
  id: string;
  report_id: string;
  report_reference: string;
  template_id: string;
  template_version: number;
  status: string;
  preview: string;
  recipient: string;
  created_by: string | null;
  approver_id: string | null;
  approved_at: string | null;
  decision_reason: string | null;
  created_at: string;
  updated_at: string;
  sandbox: boolean;
  real_delivery_available: boolean;
  simulated_log: SimulatedLog[];
}

export interface ReportDetail {
  id: string;
  reference: string;
  status: string;
  priority: string;
  received_at: string;
  updated_at: string;
  first_reviewed_at: string | null;
  incident_time: string | null;
  category: CategoryRef | null;
  reporter_requested_classification: boolean;
  description: string;
  location: {
    method: string;
    text: string | null;
    latitude: number | null;
    longitude: number | null;
    precision: string;
    accuracy_meters?: number | null;
  };
  reporter_mode: string;
  contact_available: boolean;
  duplicate_flag: boolean;
  duplicate_of: { id: string; reference: string } | null;
  reviewed_plate_text: string | null;
  closed_reason: string | null;
  assigned_team: TeamRef | null;
  is_demo: boolean;
  sensitive_view: boolean;
  evidence: EvidenceItem[];
  ai_analyses: Analysis[];
  review_actions: ReviewActionItem[];
  notifications: NotificationItem[];
  audit_timeline: AuditEventItem[];
}

export interface Dashboard {
  total: number;
  by_status: Record<string, number>;
  unreviewed: number;
  accepted: number;
  closed: number;
  duplicate_flagged: number;
  out_of_scope: number;
  elevated_priority_in_queue: number;
  oldest_awaiting_review: string | null;
  caveat: string;
}

export interface AggregateCell {
  key: string;
  label: string;
  count: number | null;
  suppressed: boolean;
  suppressed_reason?: string;
}

export interface AnalyticsMeta {
  date_from: string;
  date_to: string;
  min_cell_size: number;
  caveats: string[];
  demo_data: boolean;
  tenant: string;
}

export interface AnalyticsSummary {
  meta: AnalyticsMeta;
  total_reports: number | null;
  by_category: AggregateCell[];
  by_status_group: AggregateCell[];
  by_time_of_day: AggregateCell[];
  duplicate_rate: number | null;
  out_of_scope_rate: number | null;
  location_unknown_rate: number | null;
  median_hours_to_first_review: number | null;
}

export interface MapCell {
  count: number;
  center: [number, number];
  bounds: [[number, number], [number, number]];
}

export interface AnalyticsMap {
  meta: AnalyticsMeta;
  grid_degrees: number;
  cells: MapCell[];
  suppressed_cells: number;
}

export interface AnalyticsTrends {
  meta: AnalyticsMeta;
  weekly: AggregateCell[];
}

export interface NotificationConfig {
  sandbox_enabled: boolean;
  system_status: string;
  real_notifications: boolean;
  real_notifications_requested_by_environment: boolean;
  statement: string;
}

export interface Template {
  id: string;
  name: string;
  body: string;
  approved: boolean;
  version?: number;
}

export interface AdminUser {
  id: string;
  email: string;
  display_name: string;
  status: string;
  roles: string[];
  created_at: string;
}

export interface TenantSettings {
  id: string;
  slug: string;
  name: string;
  jurisdiction: string;
  timezone: string;
  config: Record<string, unknown>;
}
