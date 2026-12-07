import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Dashboard } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { useAsync } from "../components/useAsync";
import { STATUS_LABELS } from "../lib/copy";
import { formatDateTime } from "../lib/format";

export function DashboardPage() {
  const { data, error, loading } = useAsync(() => api<Dashboard>("/api/v1/staff/dashboard"), []);
  if (loading) return <Loading />;
  if (error || !data) return <ErrorMessage error={error} />;
  const tiles = [
    { label: "Awaiting human review", value: data.unreviewed, to: "/staff/queue?status=awaiting_review" },
    { label: "Higher review priority in queue", value: data.elevated_priority_in_queue, to: "/staff/queue?priority=elevated" },
    { label: "Accepted or assigned", value: data.accepted, to: "/staff/queue?status=accepted_for_routing,assigned" },
    { label: "Possible duplicates flagged", value: data.duplicate_flagged, to: "/staff/queue?duplicate=true" },
    { label: "Closed or resolved", value: data.closed, to: "/staff/queue?status=closed,resolved" },
    { label: "All reports", value: data.total, to: "/staff/queue" },
  ];
  return (
    <section aria-labelledby="dash-heading" className="space-y-4">
      <h1 id="dash-heading" className="text-2xl font-bold">
        Dashboard
      </h1>
      <p className="text-sm text-slate-700">{data.caveat}</p>
      <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {tiles.map((t) => (
          <li key={t.label}>
            <Link to={t.to} className="card block hover:border-brand-700">
              <span className="block text-3xl font-bold" data-testid={`tile-${t.label}`}>
                {t.value}
              </span>
              <span className="text-sm">{t.label}</span>
            </Link>
          </li>
        ))}
      </ul>
      <div className="card">
        <h2 className="mb-2 font-semibold">Reports by status</h2>
        <table className="table">
          <caption className="sr-only">Count of reports by workflow status</caption>
          <thead>
            <tr>
              <th scope="col">Status</th>
              <th scope="col">Reports</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(data.by_status).map(([status, count]) => (
              <tr key={status}>
                <td>{STATUS_LABELS[status] ?? status}</td>
                <td>{count}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2 text-sm">Oldest report awaiting review: {formatDateTime(data.oldest_awaiting_review)}</p>
      </div>
    </section>
  );
}
