import { useState } from "react";
import { api, downloadFile, query } from "../api/client";
import type { AnalyticsSummary, AnalyticsTrends } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { useAsync } from "../components/useAsync";
import { formatPercent } from "../lib/format";
import { AggregateTable, Caveats } from "./AggregateTable";
import { AnalyticsFilters, type AnalyticsFilterValue } from "./AnalyticsFilters";
import { useAuth } from "./auth";

export function AnalyticsPage() {
  const { can } = useAuth();
  const [filters, setFilters] = useState<AnalyticsFilterValue>({ date_from: "", date_to: "", category: "" });
  const [exportError, setExportError] = useState<unknown>(null);
  const qs = query({ ...filters });
  const data = useAsync(
    () =>
      Promise.all([
        api<AnalyticsSummary>(`/api/v1/staff/analytics/summary${qs}`),
        api<AnalyticsTrends>(`/api/v1/staff/analytics/trends${qs}`),
      ]),
    [qs],
  );
  return (
    <section aria-labelledby="analytics-h" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 id="analytics-h" className="text-2xl font-bold">
          Aggregate analytics
        </h1>
        {can("analytics:export") && (
          <button
            type="button"
            className="btn-secondary"
            onClick={() => {
              setExportError(null);
              downloadFile(`/api/v1/staff/analytics/export.csv${qs}`, "roadwatch-aggregates.csv").catch(setExportError);
            }}
          >
            Export aggregate CSV
          </button>
        )}
      </div>
      <ErrorMessage error={exportError} />
      <AnalyticsFilters onApply={setFilters} />
      {data.loading && <Loading />}
      <ErrorMessage error={data.error} />
      {data.data && (
        <>
          <Caveats meta={data.data[0].meta} />
          <ul className="grid grid-cols-2 gap-3 lg:grid-cols-5" data-testid="analytics-kpis">
            <Kpi label="Reports in period" value={data.data[0].total_reports === null ? "Suppressed" : String(data.data[0].total_reports)} />
            <Kpi label="Marked duplicate" value={formatPercent(data.data[0].duplicate_rate)} />
            <Kpi label="Out of scope" value={formatPercent(data.data[0].out_of_scope_rate)} />
            <Kpi label="Location unknown" value={formatPercent(data.data[0].location_unknown_rate)} />
            <Kpi
              label="Median hours to first review"
              value={data.data[0].median_hours_to_first_review === null ? "—" : String(data.data[0].median_hours_to_first_review)}
            />
          </ul>
          <div className="grid gap-4 lg:grid-cols-2">
            <AggregateTable title="Reports by category" cells={data.data[0].by_category} />
            <AggregateTable title="Reports by review stage" cells={data.data[0].by_status_group} />
            <AggregateTable title="Reports by time of day (local)" cells={data.data[0].by_time_of_day} />
            <AggregateTable title="Weekly report volume" cells={data.data[1].weekly} />
          </div>
        </>
      )}
    </section>
  );
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <li className="card">
      <span className="block text-2xl font-bold">{value}</span>
      <span className="text-sm">{label}</span>
    </li>
  );
}
