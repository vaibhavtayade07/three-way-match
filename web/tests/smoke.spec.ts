import { expect, test } from "@playwright/test";
import path from "node:path";

const PASSWORD = process.env.DEMO_PASSWORD ?? "change-me";
const INVOICE = path.resolve(__dirname, "../../data/golden/invoices/010_clean.pdf");

test("login, upload an invoice, approve it from the inbox", async ({ page }) => {
  // Login as the AP owner.
  await page.goto("/login");
  await page.getByLabel("Email").fill("owner@demo.local");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("agent-card")).toContainText("Matcha");

  // Make sure the agent asks for approval on every case (L1).
  await page.goto("/settings/autonomy");
  const current = await page.getByTestId("level-L1").getAttribute("aria-checked");
  if (current !== "true" || !(await page.getByTestId("level-L1").textContent())?.includes("Current")) {
    await page.getByTestId("level-L1").click();
    await page.getByLabel(/Reason for the change/).fill("Playwright smoke test needs L1");
    const save = page.getByRole("button", { name: /Set autonomy to L1/ });
    if (await save.isEnabled()) await save.click();
  }

  // Upload.
  await page.goto("/upload");
  await page.getByTestId("file-input").setInputFiles(INVOICE);
  const row = page.getByTestId("upload-row").first();
  await expect(row).toContainText("Awaiting approval", { timeout: 45_000 });

  // Approve from the inbox.
  await page.goto("/inbox");
  await page.getByTestId("inbox-list").locator("a").first().click();
  await expect(page.getByTestId("match-table")).toBeVisible();
  await expect(page.getByTestId("agent-timeline")).toContainText("Writer");
  await page.getByLabel("Comment").fill("Looks right");
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.locator("[data-status=posted]").first()).toBeVisible({ timeout: 30_000 });
});
