import { type FormEvent, useState } from "react";
import { api } from "../api/client";
import type { PublicCategory } from "../api/types";
import { useAsync } from "../components/useAsync";

export interface AnalyticsFilterValue {
  date_from: string;
  date_to: string;
  category: string;
}

export function AnalyticsFilters({ onApply }: { onApply: (value: AnalyticsFilterValue) => void }) {
  const categories = useAsync(() => api<PublicCategory[]>("/api/v1/public/categories"), []);
  const [value, setValue] = useState<AnalyticsFilterValue>({ date_from: "", date_to: "", category: "" });
  function submit(event: FormEvent) {
    event.preventDefault();
    onApply({
      date_from: value.date_from ? new Date(value.date_from).toISOString() : "",
      date_to: value.date_to ? new Date(value.date_to).toISOString() : "",
      category: value.category,
    });
  }
  return (
    <form onSubmit={submit} className="card grid grid-cols-1 gap-3 sm:grid-cols-4" aria-label="Analytics filters">
      <div>
        <label htmlFor="a-from" className="label">
          From
        </label>
        <input id="a-from" type="date" className="input" value={value.date_from} onChange={(e) => setValue({ ...value, date_from: e.target.value })} />
      </div>
      <div>
        <label htmlFor="a-to" className="label">
          To
        </label>
        <input id="a-to" type="date" className="input" value={value.date_to} onChange={(e) => setValue({ ...value, date_to: e.target.value })} />
      </div>
      <div>
        <label htmlFor="a-cat" className="label">
          Category
        </label>
        <select id="a-cat" className="input" value={value.category} onChange={(e) => setValue({ ...value, category: e.target.value })}>
          <option value="">All</option>
          {(categories.data ?? []).map((c) => (
            <option key={c.key} value={c.key}>
              {c.label}
            </option>
          ))}
        </select>
      </div>
      <div className="flex items-end">
        <button className="btn-primary w-full">Apply</button>
      </div>
    </form>
  );
}
