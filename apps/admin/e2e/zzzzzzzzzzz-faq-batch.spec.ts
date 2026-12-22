import { test, expect } from "@playwright/test";

test("spreadsheet FAQ preview validates and uploads only approved rows", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "Knowledge", exact: true }).click();
  await page.getByText("Import multiple FAQs from a spreadsheet").click();
  const paste = page.getByLabel("Paste FAQ rows");
  await paste.fill(
    "Question\tAnswer\nWhen do you open?\t9 AM\nwhen do you open\t10 AM",
  );
  await page.getByRole("button", { name: "Preview FAQ rows" }).click();
  await expect(page.getByRole("alert")).toContainText("repeated");
  await paste.fill(
    "Question\tAnswer\nWhen do you open?\t9 AM\nWhat is the return period?\t14 days",
  );
  await page.getByRole("button", { name: "Preview FAQ rows" }).click();
  await expect(
    page.getByText("2 FAQs ready for review.", { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByText("FAQ - When do you open?.txt", { exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Upload 2 approved FAQs" }).click();
  await expect(
    page
      .locator(".source-list article")
      .filter({ hasText: "FAQ - When do you open?.txt" }),
  ).toContainText("ready", { timeout: 20000 });
  await expect(
    page
      .locator(".source-list article")
      .filter({ hasText: "FAQ - What is the return period?.txt" }),
  ).toContainText("ready", { timeout: 20000 });
  await expect(paste).toHaveValue("");
});
