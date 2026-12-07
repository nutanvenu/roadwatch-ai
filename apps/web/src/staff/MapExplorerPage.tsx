import "leaflet/dist/leaflet.css";
import { useState } from "react";
import { MapContainer, Rectangle, TileLayer, Tooltip } from "react-leaflet";
import { api, query } from "../api/client";
import type { AnalyticsMap, PublicConfig } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { DEFAULT_CENTER } from "../components/MapPicker";
import { useAsync } from "../components/useAsync";
import { Caveats } from "./AggregateTable";
import { AnalyticsFilters, type AnalyticsFilterValue } from "./AnalyticsFilters";

export function MapExplorerPage() {
  const [filters, setFilters] = useState<AnalyticsFilterValue>({ date_from: "", date_to: "", category: "" });
  const qs = query({ ...filters });
  const data = useAsync(
    () => Promise.all([api<AnalyticsMap>(`/api/v1/staff/analytics/map${qs}`), api<PublicConfig>("/api/v1/public/config")]),
    [qs],
  );
  const max = Math.max(1, ...(data.data?.[0].cells.map((c) => c.count) ?? [1]));
  return (
    <section aria-labelledby="map-h" className="space-y-4">
      <h1 id="map-h" className="text-2xl font-bold">
        Map explorer
      </h1>
      <p className="text-sm">
        Reports are grouped into generalized grid cells. Exact points, descriptions, plate text and contact details are never
        shown here.
      </p>
      <AnalyticsFilters onApply={setFilters} />
      {data.loading && <Loading />}
      <ErrorMessage error={data.error} />
      {data.data && (
        <>
          <Caveats meta={data.data[0].meta} />
          <div className="overflow-hidden rounded-md border border-slate-400">
            <MapContainer center={data.data[0].cells[0]?.center ?? DEFAULT_CENTER} zoom={13} className="h-[480px] w-full">
              <TileLayer url={data.data[1].map_tile_url} attribution={data.data[1].map_attribution} />
              {data.data[0].cells.map((cell) => (
                <Rectangle
                  key={cell.center.join(",")}
                  bounds={cell.bounds}
                  pathOptions={{ color: "#1e3a8a", weight: 1, fillOpacity: 0.15 + 0.6 * (cell.count / max) }}
                >
                  <Tooltip>{cell.count} reports in this area</Tooltip>
                </Rectangle>
              ))}
            </MapContainer>
          </div>
          <p className="text-sm">
            {data.data[0].cells.length} areas shown · {data.data[0].suppressed_cells} areas suppressed (fewer than{" "}
            {data.data[0].meta.min_cell_size} reports) · grid ≈ {data.data[0].grid_degrees}°
          </p>
          <div className="card overflow-x-auto">
            <table className="table">
              <caption className="text-left font-semibold">Map areas (accessible table)</caption>
              <thead>
                <tr>
                  <th scope="col">Area centre (generalized)</th>
                  <th scope="col">Reports</th>
                </tr>
              </thead>
              <tbody>
                {data.data[0].cells.map((cell) => (
                  <tr key={cell.center.join(",")}>
                    <td className="font-mono">
                      {cell.center[0]}, {cell.center[1]}
                    </td>
                    <td>{cell.count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
