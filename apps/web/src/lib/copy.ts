/** Central product copy. Neutral language only; see FORBIDDEN_TERMS. */
export const FORBIDDEN_TERMS = ["offender", "guilty", "violation confirmed", "fine issued"] as const;

export const DEMO_LABEL = "DEMO DATA – NOT REAL MUNICIPAL REPORTS";
export const AI_LABEL = "AI suggestion";
export const AI_DISCLAIMER =
  "AI suggestions are advisory only. A staff member reviews every report and makes every decision.";
export const ANONYMITY_COPY = "You can submit without providing your identity.";
export const ANONYMITY_LIMITS =
  "Photos, descriptions and location details may still contain identifying information. Avoid including faces or personal details where you can.";
export const EMERGENCY_COPY =
  "This service is not monitored for emergencies. If anyone is in immediate danger, call 911 now.";
export const RECEIVED_NOT_VERIFIED =
  "Your report was received. Receiving a report does not mean the issue has been verified or that any enforcement action will occur.";
export const PROTOTYPE_NOTICE =
  "Prototype for evaluation only. Not an official municipal service and not a substitute for 911 or existing municipal channels.";

export const STATUS_LABELS: Record<string, string> = {
  received: "Received",
  screening: "Screening",
  awaiting_review: "Awaiting review",
  in_review: "In review",
  needs_information: "Needs information",
  accepted_for_routing: "Accepted for routing",
  assigned: "Assigned",
  resolved: "Resolved",
  duplicate: "Duplicate",
  insufficient_evidence: "Insufficient evidence",
  out_of_scope: "Out of scope",
  closed: "Closed",
  received_awaiting_review: "Received – awaiting review",
  under_review: "Under review",
  review_complete: "Review complete",
};

export const ACTION_LABELS: Record<string, string> = {
  claim: "Start review",
  release: "Return to queue",
  accept_for_routing: "Accept for routing",
  request_information: "Request more information",
  mark_duplicate: "Mark as duplicate",
  insufficient_evidence: "Insufficient evidence",
  out_of_scope: "Out of scope",
  resolve: "Mark resolved",
  close: "Close report",
};

/** Mirrors the server-side status machine (app/status.py) for button availability only. */
export const ACTIONS_BY_STATUS: Record<string, string[]> = {
  awaiting_review: ["claim", "accept_for_routing", "mark_duplicate", "insufficient_evidence",
    "out_of_scope", "request_information", "close"],
  in_review: ["release", "accept_for_routing", "request_information", "mark_duplicate",
    "insufficient_evidence", "out_of_scope", "close"],
  needs_information: ["claim", "accept_for_routing", "mark_duplicate", "insufficient_evidence",
    "out_of_scope", "close"],
  accepted_for_routing: ["close"],
  assigned: ["resolve", "close"],
  resolved: ["close"],
  duplicate: ["close"],
  insufficient_evidence: ["close"],
  out_of_scope: ["close"],
};

export const REASON_REQUIRED = new Set([
  "request_information",
  "insufficient_evidence",
  "out_of_scope",
  "resolve",
  "close",
]);

export const ROLE_LABELS: Record<string, string> = {
  intake_reviewer: "Intake reviewer",
  municipal_supervisor: "Municipal supervisor",
  analytics_viewer: "Analytics viewer",
  platform_administrator: "Platform administrator",
  auditor: "Auditor (read-only)",
  sensitive_evidence_viewer: "Sensitive evidence scope",
  contact_viewer: "Reporter contact scope",
};

export const NOTIFICATION_STATUS_LABELS: Record<string, string> = {
  disabled: "Disabled",
  draft: "Draft",
  pending_supervisor_approval: "Pending supervisor approval",
  "approved-sandbox": "Approved (sandbox)",
  "sent-simulated": "Sent (simulated – not delivered)",
  cancelled: "Cancelled",
};

export function containsForbiddenTerm(text: string): string | null {
  const lower = text.toLowerCase();
  return FORBIDDEN_TERMS.find((term) => lower.includes(term)) ?? null;
}
