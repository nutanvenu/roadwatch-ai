import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AiLabel } from "../components/AiLabel";
import { StatusBadge } from "../components/StatusBadge";
import { AggregateTable, Caveats } from "./AggregateTable";

describe("aggregate display", () => {
  it("shows suppressed cells without numbers", () => {
    render(
      <AggregateTable
        title="By category"
        cells={[
          { key: "a", label: "Parking", count: 12, suppressed: false },
          { key: "b", label: "School zone", count: null, suppressed: true, suppressed_reason: "small_cell" },
        ]}
      />,
    );
    expect(screen.getByRole("row", { name: /Parking 12/ })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /School zone Suppressed/ })).toBeInTheDocument();
  });

  it("always renders caveats", () => {
    render(
      <Caveats
        meta={{ date_from: "2026-01-01T00:00:00Z", date_to: "2026-02-01T00:00:00Z", min_cell_size: 5, caveats: ["Counts are citizen-submitted reports, not verified incidents."], demo_data: true, tenant: "demo" }}
      />,
    );
    expect(screen.getByRole("note")).toHaveTextContent("not verified incidents");
    expect(screen.getByRole("note")).toHaveTextContent("synthetic demo data");
  });

  it("labels AI output and uses neutral status names", () => {
    render(
      <>
        <AiLabel />
        <StatusBadge status="insufficient_evidence" />
        <StatusBadge kind="notification" status="sent-simulated" />
      </>,
    );
    expect(screen.getByText("AI suggestion")).toBeInTheDocument();
    expect(screen.getByText("Insufficient evidence")).toBeInTheDocument();
    expect(screen.getByText("Sent (simulated – not delivered)")).toBeInTheDocument();
  });
});
