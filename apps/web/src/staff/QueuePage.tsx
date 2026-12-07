import { type FormEvent, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, query } from "../api/client";
import type { CategoryRef, Page, ReportSummary } from "../api/types";
import { AiLabel } from "../components/AiLabel";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { StatusBadge } from "../components/StatusBadge";
import { useAsync } from "../components/useAsync";
import { STATUS_LABELS } from "../lib/copy";
import { formatConfidence, formatDateTime } from "../lib/format";

const STATUS_OPTIONS = [
  "",
  "awaiting_review",
  "in_review",
  "needs_information",
  "accepted_for_routing",
  "assigned",
  "resolved",
  "duplicate",
  "insufficient_evidence",
  "out_of_scope",
  "closed",
];

export function QueuePage() {
  const [params, setParams] = useSearchParams();
  const filters = {
    status: params.get("status") ?? "",
    category: params.get("category") ?? "",
    priority: params.get("priority") ?? "",
    duplicate: params.get("duplicate") ?? "",
    q: params.get("q") ?? "",
    sort: params.get("sort") ?? "priority",
  };
  const [draft, setDraft] = useState(filters);
  const [items, setItems] = useState<ReportSummary[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [moreError, setMoreError] = useState<unknown>(null);
  const categories = useAsync(() => api<CategoryRef[]>("/api/v1/staff/categories"), []);
  const key = params.toString();
  const page = useAsync(() => api<Page<ReportSummary>>(`/api/v1/staff/reports${query({ ...filters, limit: 25 })}`), [key]);

  useEffect(() => {
    if (page.data) {
      setItems(page.data.items);
      setCursor(page.data.next_cursor);
    }
  }, [page.data]);
  useEffect(() => setDraft(filters), [key]); // eslint-disable-line react-hooks/exhaustive-deps

  function apply(event: FormEvent) {
    event.preventDefault();
    const next = new URLSearchParams();
    Object.entries(draft).forEach(([k, v]) => v && next.set(k, v));
    setParams(next);
  }

  async function loadMore() {
    if (!cursor) return;
    try {
      const more = await api<Page<ReportSummary>>(`/api/v1/staff/reports${query({ ...filters, limit: 25, cursor })}`);
      setItems((prev) => [...prev, ...more.items]);
      setCursor(more.next_cursor);
    } catch (err) {
      setMoreError(err);
    }
  }

  return (
    <section aria-labelledby="queue-heading" className="space-y-4">
      <h1 id="queue-heading" className="text-2xl font-bold">
        Review queue
      </h1>
      <form onSubmit={apply} className="card grid grid-cols-1 gap-3 sm:grid-cols-3 lg:grid-cols-6" aria-label="Queue filters">
        <div>
          <label htmlFor="f-status" className="label">
            Status
          </label>
          <select id="f-status" className="input" value={draft.status} onChange={(e) => setDraft({ ...draft, status: e.target.value })}>
            {!STATUS_OPTIONS.includes(draft.status) && <option value={draft.status}>{draft.status}</option>}
            {STATUS_OPTIONS.map((s) => (
              <option key={s} value={s}>
                {s ? STATUS_LABELS[s] : "Active queue (default)"}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="f-category" className="label">
            Category
          </label>
          <select id="f-category" className="input" value={draft.category} onChange={(e) => setDraft({ ...draft, category: e.target.value })}>
            <option value="">All</option>
            {(categories.data ?? []).map((c) => (
              <option key={c.key} value={c.key}>
                {c.label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="f-priority" className="label">
            Review priority
          </label>
          <select id="f-priority" className="input" value={draft.priority} onChange={(e) => setDraft({ ...draft, priority: e.target.value })}>
            <option value="">All</option>
            <option value="elevated">Higher</option>
            <option value="normal">Normal</option>
          </select>
        </div>
        <div>
          <label htmlFor="f-dup" className="label">
            Possible duplicate
          </label>
          <select id="f-dup" className="input" value={draft.duplicate} onChange={(e) => setDraft({ ...draft, duplicate: e.target.value })}>
            <option value="">Any</option>
            <option value="true">Flagged</option>
            <option value="false">Not flagged</option>
          </select>
        </div>
        <div>
          <label htmlFor="f-q" className="label">
            Reference ID
          </label>
          <input id="f-q" className="input font-mono" value={draft.q} onChange={(e) => setDraft({ ...draft, q: e.target.value })} />
        </div>
        <div>
          <label htmlFor="f-sort" className="label">
            Sort
          </label>
          <select id="f-sort" className="input" value={draft.sort} onChange={(e) => setDraft({ ...draft, sort: e.target.value })}>
            <option value="priority">Review priority</option>
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
          </select>
        </div>
        <div className="sm:col-span-3 lg:col-span-6">
          <button className="btn-primary">Apply filters</button>
        </div>
      </form>
      {page.loading && <Loading />}
      <ErrorMessage error={page.error} />
      {!page.loading && !page.error && (
        <div className="card overflow-x-auto">
          <table className="table" data-testid="queue-table">
            <caption className="sr-only">Reports matching the filters</caption>
            <thead>
              <tr>
                <th scope="col">Reference</th>
                <th scope="col">Received</th>
                <th scope="col">Status</th>
                <th scope="col">Category</th>
                <th scope="col">
                  <AiLabel />
                </th>
                <th scope="col">Photos</th>
                <th scope="col">Priority</th>
                <th scope="col">Team</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 && (
                <tr>
                  <td colSpan={8}>No reports match these filters.</td>
                </tr>
              )}
              {items.map((r) => (
                <tr key={r.id}>
                  <td>
                    <Link className="font-mono font-semibold underline" to={`/staff/reports/${r.id}`}>
                      {r.reference}
                    </Link>
                    {r.duplicate_flag && <span className="ml-1 text-xs">(possible duplicate)</span>}
                  </td>
                  <td>{formatDateTime(r.received_at)}</td>
                  <td>
                    <StatusBadge status={r.status} />
                  </td>
                  <td>{r.category?.label ?? "Needs classification"}</td>
                  <td>
                    {r.ai_suggestion?.category
                      ? `${r.ai_suggestion.category.replace(/_/g, " ")} (${formatConfidence(r.ai_suggestion.confidence)})`
                      : "—"}
                  </td>
                  <td>{r.evidence_count}</td>
                  <td>{r.priority === "elevated" ? "Higher" : "Normal"}</td>
                  <td>{r.assigned_team?.name ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <ErrorMessage error={moreError} />
          {cursor && (
            <button type="button" className="btn-secondary mt-3" onClick={() => void loadMore()}>
              Load more reports
            </button>
          )}
        </div>
      )}
    </section>
  );
}
