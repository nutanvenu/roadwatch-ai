import { type FormEvent, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Analysis, CategoryRef, ReportDetail, TeamRef, Template } from "../api/types";
import { AiLabel } from "../components/AiLabel";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { StatusBadge } from "../components/StatusBadge";
import { useAsync } from "../components/useAsync";
import { ACTION_LABELS, ACTIONS_BY_STATUS, AI_DISCLAIMER, REASON_REQUIRED } from "../lib/copy";
import { formatBytes, formatConfidence, formatDateTime, humanize } from "../lib/format";
import { useAuth } from "./auth";

export function CaseDetailPage() {
  const { id = "" } = useParams();
  const { can } = useAuth();
  const [sensitive, setSensitive] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);
  const [notice, setNotice] = useState("");
  const report = useAsync(
    () => api<ReportDetail>(`/api/v1/staff/reports/${encodeURIComponent(id)}${sensitive ? "?include_sensitive=true" : ""}`),
    [id, sensitive],
  );
  const categories = useAsync(() => api<CategoryRef[]>("/api/v1/staff/categories"), []);

  if (report.loading && !report.data) return <Loading />;
  if (!report.data) return <ErrorMessage error={report.error} title="This report could not be loaded" />;
  const r = report.data;

  async function run<T>(work: () => Promise<T>, message: string) {
    setActionError(null);
    setNotice("");
    try {
      const result = await work();
      if (result && typeof result === "object" && "reference" in result) report.setData(result as unknown as ReportDetail);
      else report.reload();
      setNotice(message);
    } catch (err) {
      setActionError(err);
    }
  }

  return (
    <article aria-labelledby="case-heading" className="space-y-4">
      <Link to="/staff/queue" className="text-sm underline">
        ← Back to queue
      </Link>
      <header className="flex flex-wrap items-center gap-3">
        <h1 id="case-heading" className="font-mono text-2xl font-bold">
          {r.reference}
        </h1>
        <StatusBadge status={r.status} />
        <span className="text-sm">Review priority: {r.priority === "elevated" ? "Higher" : "Normal"}</span>
        {r.is_demo && <span className="rounded bg-amber-200 px-2 py-0.5 text-xs font-bold">Synthetic demo report</span>}
      </header>
      <p className="text-sm text-slate-700">
        This is a citizen-submitted report. It has not been verified unless a staff member records a review decision.
      </p>
      <div aria-live="polite" className="text-sm font-semibold text-emerald-900" data-testid="action-notice">
        {notice}
      </div>
      <ErrorMessage error={actionError} title="That action was not completed" />

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <section className="card space-y-2" aria-labelledby="details-h">
            <h2 id="details-h" className="text-lg font-semibold">
              Report details
            </h2>
            <dl className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <Item label="Category">
                {r.category?.label ?? "Not classified"}
                {r.reporter_requested_classification && " (reporter asked for help choosing)"}
              </Item>
              <Item label="Received">{formatDateTime(r.received_at)}</Item>
              <Item label="Reported time">{formatDateTime(r.incident_time)}</Item>
              <Item label="Reporter">{r.reporter_mode === "anonymous" ? "Submitted without identity" : "Contact provided (restricted)"}</Item>
              <Item label="Location">
                {r.location.method === "unknown" ? "Not known" : r.location.text ?? humanize(r.location.method)}
                {r.location.latitude !== null && (
                  <span className="block font-mono text-xs">
                    {r.location.latitude.toFixed(5)}, {r.location.longitude?.toFixed(5)} ({r.location.precision})
                  </span>
                )}
              </Item>
              <Item label="Assigned team">{r.assigned_team?.name ?? "—"}</Item>
              {r.duplicate_of && (
                <Item label="Duplicate of">
                  <Link className="font-mono underline" to={`/staff/reports/${r.duplicate_of.id}`}>
                    {r.duplicate_of.reference}
                  </Link>
                </Item>
              )}
              {r.closed_reason && <Item label="Decision reason">{r.closed_reason}</Item>}
              <Item label="Reviewed plate text">{r.reviewed_plate_text ?? "Not recorded"}</Item>
            </dl>
            <div>
              <h3 className="text-sm font-semibold">Description (as submitted)</h3>
              <p className="whitespace-pre-wrap break-words rounded bg-slate-100 p-2" data-testid="description">
                {r.description}
              </p>
            </div>
          </section>

          <EvidenceSection report={r} sensitive={sensitive} canSensitive={can("sensitive:evidence")} onToggle={setSensitive} onRefresh={report.reload} />

          {r.ai_analyses[0] && (
            <AnalysisSection
              analysis={r.ai_analyses[0]}
              count={r.ai_analyses.length}
              canRerun={can("ai:run")}
              onRerun={() => run(() => api<ReportDetail>(`/api/v1/staff/reports/${r.id}/analysis`, { method: "POST" }), "AI suggestion refreshed.")}
            />
          )}

          <Timeline report={r} />
        </div>

        <aside className="space-y-4" aria-label="Review tools">
          {can("reports:act") && <ActionsPanel report={r} onAction={(body, label) => run(() => api<ReportDetail>(`/api/v1/staff/reports/${r.id}/actions`, { body }), label)} />}
          {can("reports:assign") && r.status === "accepted_for_routing" && (
            <AssignPanel onAssign={(teamId, note) => run(() => api<ReportDetail>(`/api/v1/staff/reports/${r.id}/assign`, { body: { team_id: teamId, note: note || null } }), "Report assigned.")} />
          )}
          {can("reports:correct") && (
            <CorrectionPanel
              categories={categories.data ?? []}
              canPlate={can("sensitive:evidence")}
              onSave={(body) => run(() => api<ReportDetail>(`/api/v1/staff/reports/${r.id}`, { method: "PATCH", body }), "Correction recorded.")}
            />
          )}
          {r.contact_available && <ContactPanel reportId={r.id} allowed={can("sensitive:contact")} />}
          {can("notifications:draft") && (
            <NotificationPanel report={r} onDraft={(templateId) => run(() => api(`/api/v1/staff/reports/${r.id}/notifications`, { body: { template_id: templateId } }), "Sandbox notification draft created.")} />
          )}
        </aside>
      </div>
    </article>
  );
}

function Item({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-sm font-semibold">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function EvidenceSection({
  report,
  sensitive,
  canSensitive,
  onToggle,
  onRefresh,
}: {
  report: ReportDetail;
  sensitive: boolean;
  canSensitive: boolean;
  onToggle: (value: boolean) => void;
  onRefresh: () => void;
}) {
  return (
    <section className="card space-y-3" aria-labelledby="evidence-h">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="evidence-h" className="text-lg font-semibold">
          Evidence ({report.evidence.length})
        </h2>
        <div className="flex flex-wrap gap-2">
          {canSensitive && (
            <button type="button" className="btn-secondary" aria-pressed={sensitive} onClick={() => onToggle(!sensitive)}>
              {sensitive ? "Hide sensitive view" : "Open sensitive view (audited)"}
            </button>
          )}
          <button type="button" className="btn-secondary" onClick={onRefresh}>
            Refresh image links
          </button>
        </div>
      </div>
      <p className="text-sm text-slate-700">
        {sensitive
          ? "Sensitive view: unblurred working copies, exact location and plate candidates. This access is recorded in the audit log."
          : "Standard view shows blurred previews and generalized location. Image links expire after about two minutes."}
      </p>
      {report.evidence.length === 0 && <p>No photos were submitted.</p>}
      <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {report.evidence.map((e, i) => (
          <li key={e.id} className="space-y-1">
            <img
              src={sensitive && e.derivative_url ? e.derivative_url : e.preview_url}
              alt={`Evidence ${i + 1} (${sensitive ? "working copy" : "blurred preview"})`}
              className="w-full rounded border border-slate-300 bg-slate-200"
            />
            <p className="text-xs">
              {e.mime_type} · {formatBytes(e.size_bytes)} · {e.width}×{e.height} · metadata removed: {e.metadata_removed ? "yes" : "no"}
            </p>
            {sensitive && e.original_url && (
              <a className="text-xs underline" href={e.original_url} target="_blank" rel="noreferrer noopener">
                Open restricted original (short-lived link)
              </a>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function AnalysisSection({ analysis, count, canRerun, onRerun }: { analysis: Analysis; count: number; canRerun: boolean; onRerun: () => void }) {
  const out = analysis.output;
  return (
    <section className="card space-y-3 border-violet-300" aria-labelledby="ai-h" data-testid="ai-panel">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="ai-h" className="flex items-center gap-2 text-lg font-semibold">
          <AiLabel /> Screening output
        </h2>
        {canRerun && (
          <button type="button" className="btn-secondary" onClick={onRerun}>
            Re-run AI suggestion
          </button>
        )}
      </div>
      <p className="text-sm font-semibold">{AI_DISCLAIMER}</p>
      <dl className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <Item label="Suggested category">
          {out.classification.category ? humanize(out.classification.category) : "No suggestion"} ({formatConfidence(out.classification.confidence)} confidence)
        </Item>
        <Item label="Rationale">{out.classification.rationale}</Item>
        <Item label="Evidence quality flags">{out.evidence_quality.flags.length ? out.evidence_quality.flags.map(humanize).join(", ") : "None"}</Item>
        <Item label="Uncertainty flags">{out.classification.uncertainty_flags.length ? out.classification.uncertainty_flags.map(humanize).join(", ") : "None"}</Item>
      </dl>
      <div>
        <h3 className="text-sm font-semibold">Plate-like text candidates (OCR, synthetic in demo)</h3>
        {out.plate_candidates.length === 0 ? (
          <p className="text-sm">None detected.</p>
        ) : (
          <ul className="text-sm">
            {out.plate_candidates.map((p, i) => (
              <li key={`${p.text}-${i}`} className="font-mono">
                {p.text} <span className="font-sans">({formatConfidence(p.confidence)})</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div>
        <h3 className="text-sm font-semibold">Possible duplicates</h3>
        {out.duplicate_candidates.length === 0 ? (
          <p className="text-sm">None found.</p>
        ) : (
          <ul className="text-sm">
            {out.duplicate_candidates.map((d) => (
              <li key={d.report_id}>
                <Link className="font-mono underline" to={`/staff/reports/${d.report_id}`}>
                  {d.public_reference}
                </Link>{" "}
                – similarity {formatConfidence(d.similarity)} ({d.signals.map(humanize).join(", ")})
              </li>
            ))}
          </ul>
        )}
      </div>
      <p className="text-xs text-slate-700">
        Provider {analysis.provider} · model {analysis.model_name} {analysis.model_version} · prompt {analysis.prompt_version} ·{" "}
        {formatDateTime(analysis.created_at)} · {count} analysis run(s)
      </p>
    </section>
  );
}

function ActionsPanel({ report, onAction }: { report: ReportDetail; onAction: (body: Record<string, unknown>, label: string) => Promise<void> }) {
  const available = ACTIONS_BY_STATUS[report.status] ?? [];
  const [action, setAction] = useState(available[0] ?? "");
  const [reason, setReason] = useState("");
  const [duplicateRef, setDuplicateRef] = useState("");
  const current = available.includes(action) ? action : available[0] ?? "";
  if (available.length === 0) {
    return (
      <section className="card">
        <h2 className="text-lg font-semibold">Review decision</h2>
        <p className="text-sm">No further review actions are available for this status.</p>
      </section>
    );
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    await onAction(
      { action: current, reason: reason.trim() || null, duplicate_of_reference: current === "mark_duplicate" ? duplicateRef.trim() || null : null },
      `${ACTION_LABELS[current]} recorded.`,
    );
    setReason("");
  }
  return (
    <section className="card space-y-3" aria-labelledby="actions-h">
      <h2 id="actions-h" className="text-lg font-semibold">
        Review decision
      </h2>
      <p className="text-sm">Decisions are made by staff. AI suggestions do not change report status.</p>
      <form onSubmit={submit} className="space-y-3">
        <div>
          <label htmlFor="action" className="label">
            Action
          </label>
          <select id="action" className="input" value={current} onChange={(e) => setAction(e.target.value)}>
            {available.map((a) => (
              <option key={a} value={a}>
                {ACTION_LABELS[a]}
              </option>
            ))}
          </select>
        </div>
        {current === "mark_duplicate" && (
          <div>
            <label htmlFor="dup-ref" className="label">
              Duplicate of (reference ID)
            </label>
            <input id="dup-ref" className="input font-mono" value={duplicateRef} onChange={(e) => setDuplicateRef(e.target.value)} />
          </div>
        )}
        <div>
          <label htmlFor="reason" className="label">
            Reason or comment {REASON_REQUIRED.has(current) ? "(required)" : "(optional)"}
          </label>
          <textarea id="reason" className="input min-h-[80px]" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={2000} />
        </div>
        <button className="btn-primary w-full">Record decision</button>
      </form>
    </section>
  );
}

function AssignPanel({ onAssign }: { onAssign: (teamId: string, note: string) => Promise<void> }) {
  const teams = useAsync(() => api<TeamRef[]>("/api/v1/staff/teams"), []);
  const [teamId, setTeamId] = useState("");
  const [note, setNote] = useState("");
  return (
    <section className="card space-y-3" aria-labelledby="assign-h">
      <h2 id="assign-h" className="text-lg font-semibold">
        Assign to team
      </h2>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          void onAssign(teamId, note);
        }}
      >
        <div>
          <label htmlFor="team" className="label">
            Team
          </label>
          <select id="team" className="input" value={teamId} onChange={(e) => setTeamId(e.target.value)} required>
            <option value="">Choose a team</option>
            {(teams.data ?? []).map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="assign-note" className="label">
            Note (optional)
          </label>
          <input id="assign-note" className="input" value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
        <button className="btn-primary w-full" disabled={!teamId}>
          Assign
        </button>
      </form>
    </section>
  );
}

function CorrectionPanel({ categories, canPlate, onSave }: { categories: CategoryRef[]; canPlate: boolean; onSave: (body: Record<string, unknown>) => Promise<void> }) {
  const [category, setCategory] = useState("");
  const [plate, setPlate] = useState("");
  const [reason, setReason] = useState("");
  return (
    <section className="card space-y-3" aria-labelledby="correct-h">
      <h2 id="correct-h" className="text-lg font-semibold">
        Record a correction
      </h2>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const body: Record<string, unknown> = { reason: reason || null };
          if (category) body.category_key = category;
          if (plate) body.plate_text = plate;
          void onSave(body).then(() => {
            setPlate("");
            setReason("");
          });
        }}
      >
        <div>
          <label htmlFor="corr-cat" className="label">
            Category
          </label>
          <select id="corr-cat" className="input" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">No change</option>
            {categories.map((c) => (
              <option key={c.key} value={c.key}>
                {c.label}
              </option>
            ))}
          </select>
        </div>
        {canPlate && (
          <div>
            <label htmlFor="corr-plate" className="label">
              Reviewed plate text (sensitive)
            </label>
            <input id="corr-plate" className="input font-mono" value={plate} onChange={(e) => setPlate(e.target.value)} maxLength={16} />
            <p className="hint">Letters, digits, spaces or dashes; or “unreadable”.</p>
          </div>
        )}
        <div>
          <label htmlFor="corr-reason" className="label">
            Reason
          </label>
          <input id="corr-reason" className="input" value={reason} onChange={(e) => setReason(e.target.value)} />
        </div>
        <button className="btn-secondary w-full" disabled={!category && !plate}>
          Save correction
        </button>
      </form>
    </section>
  );
}

function ContactPanel({ reportId, allowed }: { reportId: string; allowed: boolean }) {
  const [contact, setContact] = useState<{ contact_type: string; contact_value: string } | null>(null);
  const [error, setError] = useState<unknown>(null);
  return (
    <section className="card space-y-2" aria-labelledby="contact-h">
      <h2 id="contact-h" className="text-lg font-semibold">
        Reporter contact
      </h2>
      {!allowed && <p className="text-sm">Contact details exist but need the reporter contact permission scope.</p>}
      {allowed && !contact && (
        <button
          type="button"
          className="btn-secondary w-full"
          onClick={() => {
            api<{ contact_type: string; contact_value: string }>(`/api/v1/staff/reports/${reportId}/contact`).then(setContact).catch(setError);
          }}
        >
          Reveal contact (audited)
        </button>
      )}
      {contact && (
        <p>
          {humanize(contact.contact_type)}: <span className="font-mono">{contact.contact_value}</span>
        </p>
      )}
      <ErrorMessage error={error} />
    </section>
  );
}

function NotificationPanel({ report, onDraft }: { report: ReportDetail; onDraft: (templateId: string) => Promise<void> }) {
  const templates = useAsync(() => api<Template[]>("/api/v1/staff/notifications/templates"), []);
  const [templateId, setTemplateId] = useState("");
  const approved = (templates.data ?? []).filter((t) => t.approved);
  return (
    <section className="card space-y-3" aria-labelledby="notif-h">
      <h2 id="notif-h" className="text-lg font-semibold">
        Notification sandbox
      </h2>
      <p className="text-sm">Drafts use approved neutral templates. Nothing is delivered to anyone.</p>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          void onDraft(templateId || approved[0]?.id || "");
        }}
      >
        <div>
          <label htmlFor="template" className="label">
            Approved template
          </label>
          <select id="template" className="input" value={templateId} onChange={(e) => setTemplateId(e.target.value)}>
            {approved.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
        </div>
        <button className="btn-secondary w-full" disabled={approved.length === 0}>
          Create sandbox draft
        </button>
      </form>
      {report.notifications.length > 0 && (
        <ul className="text-sm">
          {report.notifications.map((n) => (
            <li key={n.id} className="flex items-center gap-2">
              <StatusBadge kind="notification" status={n.status} />
              <Link className="underline" to={`/staff/notifications?id=${n.id}`}>
                Open in sandbox
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Timeline({ report }: { report: ReportDetail }) {
  const entries = [
    ...report.review_actions.map((a) => ({
      id: `r-${a.id}`,
      at: a.created_at,
      title: a.from_status !== a.to_status && a.to_status ? `${humanize(a.action)}: ${humanize(a.from_status ?? "")} → ${humanize(a.to_status)}` : humanize(a.action),
      detail: [a.field ? `Field: ${a.field}` : null, a.reason ? `Reason: ${a.reason}` : null].filter(Boolean).join(" · "),
      kind: "Review",
    })),
    ...report.audit_timeline.map((e) => ({
      id: `a-${e.id}`,
      at: e.occurred_at,
      title: e.action,
      detail: e.actor_roles.length ? `Roles: ${e.actor_roles.join(", ")}` : e.actor_id ? "" : "System",
      kind: "Audit",
    })),
  ].sort((a, b) => b.at.localeCompare(a.at));
  return (
    <section className="card" aria-labelledby="timeline-h">
      <h2 id="timeline-h" className="mb-2 text-lg font-semibold">
        Review and audit timeline
      </h2>
      <ol className="space-y-2" data-testid="timeline">
        {entries.map((e) => (
          <li key={e.id} className="border-l-4 border-slate-300 pl-3">
            <p className="text-sm font-semibold">
              <span className="mr-2 rounded bg-slate-200 px-1 text-xs">{e.kind}</span>
              {e.title}
            </p>
            <p className="text-xs text-slate-700">
              {formatDateTime(e.at)} {e.detail && `· ${e.detail}`}
            </p>
          </li>
        ))}
      </ol>
    </section>
  );
}
