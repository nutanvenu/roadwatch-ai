import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ReceiptPage } from "./ReceiptPage";
import { ReportWizard } from "./ReportWizard";

vi.mock("../components/MapPicker", () => ({
  DEFAULT_CENTER: [43.65, -79.38],
  MapPicker: () => <div data-testid="map" />,
}));

const config = {
  tenant: { slug: "demo", name: "Demo Municipality (fictional)" },
  demo_mode: true,
  privacy_notice: "You can submit without providing your identity. Notice text.",
  privacy_notice_version: "v1.0",
  emergency_notice: "Call 911",
  anonymity_statement: "You can submit without providing your identity.",
  max_evidence: 5,
  max_upload_bytes: 10485760,
  accepted_types: ["image/jpeg", "image/png"],
  map_tile_url: "",
  map_attribution: "",
  timezone: "America/Toronto",
};
const categories = [{ key: "parking_obstruction", label: "Parking / curbside obstruction", examples: "", parent_key: null }];

function respond(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/public/config")) return respond(config);
    if (url.endsWith("/public/categories")) return respond(categories);
    if (url.endsWith("/public/reports") && init?.method === "POST") {
      return respond({ reference: "RW-TEST-AAAA-BBBB", receipt_token: "rt", upload_token: "ut", upload_expires_at: "", status: "received", max_evidence: 5, max_upload_bytes: 1, message: "" }, 201);
    }
    if (url.endsWith("/submit")) {
      return respond({ reference: "RW-TEST-AAAA-BBBB", status: "received_awaiting_review", received_at: new Date().toISOString(), evidence_count: 0, message: "", next_steps: ["Staff review reports."] });
    }
    return respond({ code: "NOT_FOUND", message: "nope" }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => vi.unstubAllGlobals());

function renderWizard() {
  const router = createMemoryRouter(
    [
      { path: "/", element: <ReportWizard /> },
      { path: "/receipt", element: <ReceiptPage /> },
      { path: "/status", element: <p>status</p> },
    ],
    { initialEntries: ["/"] },
  );
  render(<RouterProvider router={router} />);
}

describe("ReportWizard", () => {
  it("shows the emergency notice and blocks reporting when someone is in danger", async () => {
    const user = userEvent.setup();
    renderWizard();
    expect(await screen.findByTestId("emergency-notice")).toHaveTextContent("911");
    expect(screen.getAllByText(/You can submit without providing your identity/).length).toBeGreaterThan(0);
    await user.click(screen.getByLabelText("Yes"));
    expect(screen.getByRole("link", { name: "Call 911" })).toHaveAttribute("href", "tel:911");
    expect(screen.queryByRole("button", { name: "Start a report" })).not.toBeInTheDocument();
  });

  it("submits an anonymous report with location unknown and shows the receipt", async () => {
    const user = userEvent.setup();
    renderWizard();
    await user.click(await screen.findByLabelText("No"));
    await user.click(screen.getByRole("button", { name: "Start a report" }));

    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByText(/Choose a category/)).toBeInTheDocument();
    await user.click(screen.getByLabelText(/Parking \/ curbside obstruction/));
    await user.type(screen.getByLabelText("Describe what you saw"), "Vehicle blocking the curb ramp at the corner.");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    await user.click(screen.getByRole("button", { name: "I don’t know the location" }));
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await user.click(screen.getByRole("button", { name: "Continue without photos" }));

    expect(screen.getByLabelText("Submit without identity (default)")).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Continue" }));

    await user.click(screen.getByRole("button", { name: "Submit report" }));
    expect(screen.getByText(/confirm you have read the privacy notice/)).toBeInTheDocument();
    await user.click(screen.getByLabelText(/I have read the privacy notice/));
    await user.click(screen.getByRole("button", { name: "Submit report" }));

    expect(await screen.findByRole("heading", { name: "Report received – not verified" })).toBeInTheDocument();
    expect(screen.getByTestId("reference")).toHaveTextContent("RW-TEST-AAAA-BBBB");
    expect(screen.getByTestId("receipt")).toHaveTextContent("does not mean the issue has been verified");

    const createCall = fetchMock.mock.calls.find(([url, init]) => String(url).endsWith("/public/reports") && (init as RequestInit)?.method === "POST");
    const init = createCall?.[1] as RequestInit;
    const body = JSON.parse(String(init.body)) as Record<string, unknown>;
    expect(body.reporter).toEqual({ mode: "anonymous" });
    expect(body.location).toEqual({ method: "unknown" });
    expect((init.headers as Record<string, string>)["Idempotency-Key"]).toBeTruthy();
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("/submit"))).toBe(true));
  });
});
