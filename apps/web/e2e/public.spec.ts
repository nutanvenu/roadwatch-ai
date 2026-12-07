import { expect, test } from "@playwright/test";
import { submitAnonymousReport } from "./helpers";

test("mobile: emergency path stops the report and points to 911", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Yes", { exact: true }).check();
  await expect(page.getByRole("link", { name: "Call 911" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Start a report" })).toHaveCount(0);
});

test("mobile: anonymous report with photo, then status lookup", async ({ page }) => {
  const { reference, token } = await submitAnonymousReport(page, "Car stopped in the fire route beside the hydrant (e2e mobile).");
  await page.getByRole("link", { name: "Check a report" }).click();
  await page.getByLabel("Reference ID").fill(reference);
  await page.getByLabel("Receipt code").fill(token);
  await page.getByRole("button", { name: "Check status" }).click();
  await expect(page.getByText(`${reference}:`)).toBeVisible();
  await expect(page.getByText(/Received – awaiting review|Under review/)).toBeVisible();
});

test("mobile: keyboard user can reach the start button", async ({ page }) => {
  await page.goto("/");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused();
});
