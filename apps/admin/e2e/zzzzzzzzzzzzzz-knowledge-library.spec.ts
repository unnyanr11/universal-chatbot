import { test, expect } from "@playwright/test";

test("organize source, stage a text revision and activate it", async ({
  page,
}) => {
  test.setTimeout(90_000);
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "Knowledge", exact: true }).click();
  await page.getByText("Write information or FAQs directly").click();
  await page.getByLabel("Source title").fill("Library policy");
  await page
    .getByLabel("Information", { exact: true })
    .fill("Warranty is twelve months.");
  await page.getByRole("button", { name: "Add written source" }).click();
  const source = page
    .locator(".source-list article")
    .filter({ hasText: "Library policy.txt" });
  await expect(source).toContainText("ready", { timeout: 25000 });
  await source.getByRole("button", { name: "Organize" }).click();
  await source.getByLabel("Folder name").fill("Policies");
  await source.getByLabel("Tags (comma separated)").fill("warranty, support");
  await source.getByRole("button", { name: "Save labels" }).click();
  await expect(source).toContainText("Policies · warranty · support");
  await page
    .getByRole("combobox", { name: "Folder", exact: true })
    .selectOption("Policies");
  await expect(source).toHaveCount(1);
  await source.getByRole("button", { name: "Edit text" }).click();
  await source.getByLabel("Source content").fill("Warranty is six months.");
  await source.getByRole("button", { name: "Prepare revision" }).click();
  await expect(source).toHaveCount(2);
  const activate = page.getByRole("button", { name: "Use revision in draft" });
  await expect(activate).toBeVisible({ timeout: 25000 });
  page.once("dialog", (dialog) => dialog.accept());
  await activate.click();
  await expect(page.getByText(/Revision included in draft/)).toBeVisible();
  await page
    .getByRole("combobox", { name: "Source status" })
    .selectOption("ready");
  await expect(source).toHaveCount(1);
});
