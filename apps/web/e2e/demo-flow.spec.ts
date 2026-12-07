import { expect, test } from "@playwright/test";
import { staffPage, submitAnonymousReport } from "./helpers";

const FORBIDDEN = /offender|guilty|violation confirmed|fine issued/i;

test("Appendix C demo: anonymous report → AI suggestion → human review → sandbox notification → aggregate dashboard", async ({ browser }) => {
  // 1. Anonymous public report
  const publicPage = await (await browser.newContext()).newPage();
  const { reference } = await submitAnonymousReport(publicPage, "Vehicle parked across the fire route next to the hydrant, e2e demo.");

  // 2. Reviewer sees the AI suggestion (advisory only)
  const reviewer = await staffPage(browser, "reviewer");
  await reviewer.goto(`/staff/queue?q=${reference}`);
  await reviewer.getByRole("link", { name: reference }).click();
  await expect(reviewer.getByRole("heading", { name: reference })).toBeVisible();
  const ai = reviewer.getByTestId("ai-panel");
  await expect(ai).toContainText("AI suggestion");
  await expect(ai).toContainText("advisory only");
  await expect(ai).toContainText("Emergency access");
  await expect(ai).toContainText("[restricted");
  await expect(reviewer.getByText("Awaiting review").first()).toBeVisible();
  expect(await reviewer.locator("main").innerText()).not.toMatch(FORBIDDEN);

  // 3. Human review decision
  await reviewer.getByLabel("Action").selectOption("claim");
  await reviewer.getByRole("button", { name: "Record decision" }).click();
  await expect(reviewer.getByTestId("action-notice")).toContainText("Start review recorded");
  await reviewer.getByLabel("Action").selectOption("accept_for_routing");
  await reviewer.getByLabel(/Reason or comment/).fill("Photo and location are consistent with the description.");
  await reviewer.getByRole("button", { name: "Record decision" }).click();
  await expect(reviewer.getByText("Accepted for routing").first()).toBeVisible();

  // 4. Sandbox notification: reviewer drafts, supervisor approves and simulates
  await reviewer.getByRole("button", { name: "Create sandbox draft" }).click();
  await expect(reviewer.getByTestId("action-notice")).toContainText("Sandbox notification draft created");
  await reviewer.getByRole("link", { name: "Open in sandbox" }).click();
  const draft = reviewer.getByTestId("notification").filter({ hasText: reference });
  await expect(draft).toContainText("SANDBOX – NOT SENT");
  await draft.getByRole("button", { name: "Submit for approval" }).click();
  await expect(draft).toContainText("Pending supervisor approval");

  const supervisor = await staffPage(browser, "supervisor");
  await supervisor.goto(`/staff/queue?q=${reference}`);
  await supervisor.getByRole("link", { name: reference }).click();
  await supervisor.getByLabel("Team", { exact: true }).selectOption({ index: 1 });
  await supervisor.getByRole("button", { name: "Assign" }).click();
  await expect(supervisor.getByText("Assigned", { exact: true }).first()).toBeVisible();

  await supervisor.getByRole("link", { name: "Notification sandbox" }).click();
  const pending = supervisor.getByTestId("notification").filter({ hasText: reference });
  await pending.getByRole("button", { name: "Approve (sandbox)" }).click();
  await expect(pending).toContainText("Approved (sandbox)");
  await pending.getByRole("button", { name: "Attempt real send" }).click();
  await expect(supervisor.getByRole("alert")).toContainText("FEATURE_REAL_NOTIFICATIONS=false");
  await pending.getByRole("button", { name: "Simulate send (no delivery)" }).click();
  await expect(pending).toContainText("Sent (simulated – not delivered)");
  await expect(pending).toContainText("simulated:email:not_delivered");

  // 5. Aggregate dashboard
  const analyst = await staffPage(browser, "analyst");
  await expect(analyst).toHaveURL(/\/staff\/analytics/);
  await expect(analyst.getByRole("note", { name: "Analytics caveats" })).toContainText("not verified incidents");
  await expect(analyst.getByTestId("analytics-kpis")).toBeVisible();
  const text = await analyst.locator("main").innerText();
  expect(text).not.toContain(reference);
  expect(text).not.toMatch(/SYN[A-Z0-9]/);
  await analyst.getByRole("link", { name: "Map explorer" }).click();
  await expect(analyst.getByText(/areas suppressed/)).toBeVisible();

  // Audit trail captured the review
  const auditor = await staffPage(browser, "auditor");
  await auditor.getByRole("link", { name: "Audit log" }).click();
  await auditor.getByRole("button", { name: "Verify hash chain" }).click();
  await expect(auditor.getByText(/Chain intact/)).toBeVisible();
});

test("RBAC in the UI: analyst cannot open the review queue; reviewer sees no admin link", async ({ browser }) => {
  const analyst = await staffPage(browser, "analyst");
  await expect(analyst.getByRole("link", { name: "Review queue" })).toHaveCount(0);
  await analyst.goto("/staff/queue");
  await expect(analyst.getByText("Not available for your role")).toBeVisible();
  const reviewer = await staffPage(browser, "reviewer");
  await expect(reviewer.getByRole("link", { name: "Admin" })).toHaveCount(0);
});
