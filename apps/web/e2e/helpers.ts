import { type Browser, expect, type Page } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const PASSWORD = process.env.SEED_STAFF_PASSWORD ?? "RoadWatch-demo-2026!";
export const FIXTURE = path.join(path.dirname(fileURLToPath(import.meta.url)), "fixtures", "synthetic-curb.jpg");

export async function staffPage(browser: Browser, handle: string): Promise<Page> {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto("/staff/login");
  await page.getByLabel("Email").fill(`${handle}@demo.roadwatch.test`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  return page;
}

export async function submitAnonymousReport(page: Page, description: string): Promise<{ reference: string; token: string }> {
  await page.goto("/");
  await expect(page.getByText("DEMO DATA – NOT REAL MUNICIPAL REPORTS")).toBeVisible();
  await expect(page.getByTestId("emergency-notice")).toContainText("911");
  await page.getByLabel("No", { exact: true }).check();
  await page.getByRole("button", { name: "Start a report" }).click();

  await page.getByLabel(/Emergency access/).check();
  await page.getByLabel("Describe what you saw").fill(description);
  await page.getByRole("button", { name: "Continue" }).click();

  await page.getByText("Enter coordinates instead (keyboard-friendly)").click();
  await page.getByLabel("Latitude").fill("43.6519");
  await page.getByLabel("Longitude").fill("-79.3811");
  await expect(page.getByTestId("location-summary")).toContainText("Map pin");
  await page.getByRole("button", { name: "Continue" }).click();

  await page.locator("#files").setInputFiles(FIXTURE);
  await expect(page.getByRole("img", { name: /Selected upload 1/ })).toBeVisible();
  await page.getByRole("button", { name: "Continue", exact: true }).click();

  await expect(page.getByText("You can submit without providing your identity.").first()).toBeVisible();
  await expect(page.getByLabel("Submit without identity (default)")).toBeChecked();
  await page.getByRole("button", { name: "Continue" }).click();

  await page.getByLabel(/I have read the privacy notice/).check();
  await page.getByRole("button", { name: "Submit report" }).click();
  await expect(page.getByRole("heading", { name: "Report received – not verified" })).toBeVisible();
  await expect(page.getByTestId("receipt")).toContainText("does not mean the issue has been verified");
  const reference = (await page.getByTestId("reference").innerText()).trim();
  const token = (await page.getByTestId("receipt-token").innerText()).trim();
  expect(reference).toMatch(/^RW-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$/);
  return { reference, token };
}
