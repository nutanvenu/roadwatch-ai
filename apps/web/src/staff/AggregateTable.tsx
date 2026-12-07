import type { AggregateCell, AnalyticsMeta } from "../api/types";
import { formatDateTime } from "../lib/format";

export function Caveats({ meta }: { meta: AnalyticsMeta }) {
  return (
    <div className="rounded-md border border-slate-400 bg-slate-100 p-3 text-sm" role="note" aria-label="Analytics caveats">
      <p className="font-semibold">
        Aggregate data only · cells under {meta.min_cell_size} reports are suppressed · {formatDateTime(meta.date_from)} –{" "}
        {formatDateTime(meta.date_to)}
        {meta.demo_data && " · synthetic demo data"}
      </p>
      <ul className="ml-5 list-disc">
        {meta.caveats.map((c) => (
          <li key={c}>{c}</li>
        ))}
      </ul>
    </div>
  );
}

export function AggregateTable({ title, cells }: { title: string; cells: AggregateCell[] }) {
  const max = Math.max(1, ...cells.map((c) => c.count ?? 0));
  return (
    <div className="card">
      <h2 className="mb-2 font-semibold">{title}</h2>
      <table className="table">
        <caption className="sr-only">{title}</caption>
        <thead>
          <tr>
            <th scope="col">Group</th>
            <th scope="col">Reports</th>
            <th scope="col" aria-hidden="true">
              <span className="sr-only">Bar</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {cells.map((c) => (
            <tr key={c.key}>
              <td>{c.label}</td>
              <td>{c.suppressed ? <span title={c.suppressed_reason}>Suppressed (&lt;5)</span> : c.count}</td>
              <td className="w-1/2" aria-hidden="true">
                {!c.suppressed && c.count !== null && (
                  <div className="h-3 rounded bg-brand-600" style={{ width: `${Math.max(2, (c.count / max) * 100)}%` }} />
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
