import { type FormEvent, useEffect, useState } from "react";
import { api, downloadFile, query } from "../api/client";
import type { AuditEventItem } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { useAsync } from "../components/useAsync";
import { formatDateTime } from "../lib/format";
import { useAuth } from "./auth";

interface AuditPage {
  items: AuditEventItem[];
  next_cursor: number | null;
}

export function AuditLogPage() {
  const { can } = useAuth();
  const [filters, setFilters] = useState({ action: "", resource_id: "" });
  const [draft, setDraft] = useState(filters);
  const [items, setItems] = useState<AuditEventItem[]>([]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [verify, setVerify] = useState<{ valid: boolean; checked: number; broken_at: string | null } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const qs = query({ ...filters, limit: 50 });
  const page = useAsync(() => api<AuditPage>(`/api/v1/admin/audit-events${qs}`), [qs]);

  useEffect(() => {
    if (page.data) {
      setItems(page.data.items);
      setCursor(page.data.next_cursor);
    }
  }, [page.data]);

  function apply(event: FormEvent) {
    event.preventDefault();
    setFilters(draft);
  }

  return (
    <section aria-labelledby="audit-h" className="space-y-4">
      <h1 id="audit-h" className="text-2xl font-bold">
        Audit log
      </h1>
      <p className="text-sm">
        Append-only, hash-chained record of staff and system actions. Plate text, contact details, descriptions, coordinates and
        signed links are redacted before storage.
      </p>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="btn-secondary"
          onClick={() => {
            setError(null);
            api<{ valid: boolean; checked: number; broken_at: string | null }>("/api/v1/admin/audit-events/verify").then(setVerify).catch(setError);
          }}
        >
          Verify hash chain
        </button>
        {can("audit:export") && (
          <button
            type="button"
            className="btn-secondary"
            onClick={() => downloadFile(`/api/v1/admin/audit-events/export.csv${query(filters)}`, "roadwatch-audit.csv").catch(setError)}
          >
            Export CSV
          </button>
        )}
      </div>
      {verify && (
        <p role="status" className={`font-semibold ${verify.valid ? "text-emerald-900" : "text-red-800"}`}>
          {verify.valid ? `Chain intact – ${verify.checked} events checked.` : `Chain broken at event ${verify.broken_at}.`}
        </p>
      )}
      <ErrorMessage error={error} />
      <form onSubmit={apply} className="card grid grid-cols-1 gap-3 sm:grid-cols-3" aria-label="Audit filters">
        <div>
          <label htmlFor="au-action" className="label">
            Action (e.g. report.sensitive_viewed)
          </label>
          <input id="au-action" className="input" value={draft.action} onChange={(e) => setDraft({ ...draft, action: e.target.value })} />
        </div>
        <div>
          <label htmlFor="au-res" className="label">
            Resource ID
          </label>
          <input id="au-res" className="input font-mono" value={draft.resource_id} onChange={(e) => setDraft({ ...draft, resource_id: e.target.value })} />
        </div>
        <div className="flex items-end">
          <button className="btn-primary w-full">Filter</button>
        </div>
      </form>
      {page.loading && <Loading />}
      <ErrorMessage error={page.error} />
      <div className="card overflow-x-auto">
        <table className="table" data-testid="audit-table">
          <caption className="sr-only">Audit events</caption>
          <thead>
            <tr>
              <th scope="col">Time</th>
              <th scope="col">Action</th>
              <th scope="col">Resource</th>
              <th scope="col">Actor roles</th>
              <th scope="col">Details (redacted)</th>
            </tr>
          </thead>
          <tbody>
            {items.map((e) => (
              <tr key={e.id}>
                <td className="whitespace-nowrap text-xs">{formatDateTime(e.occurred_at)}</td>
                <td className="font-mono text-xs">{e.action}</td>
                <td className="text-xs">
                  {e.resource_type}
                  <span className="block font-mono">{e.resource_id}</span>
                </td>
                <td className="text-xs">{e.actor_roles.join(", ") || (e.actor_id ? "—" : "system")}</td>
                <td className="max-w-md break-words font-mono text-xs">{JSON.stringify(e.metadata)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {cursor !== null && (
          <button
            type="button"
            className="btn-secondary mt-3"
            onClick={() => {
              api<AuditPage>(`/api/v1/admin/audit-events${query({ ...filters, limit: 50, cursor })}`)
                .then((more) => {
                  setItems((prev) => [...prev, ...more.items]);
                  setCursor(more.next_cursor);
                })
                .catch(setError);
            }}
          >
            Load older events
          </button>
        )}
      </div>
    </section>
  );
}
