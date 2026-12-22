import { test, expect } from "@playwright/test";

test("owner can pause and restore AI generation with a persistent daily limit", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  const budget = page.getByRole("region", { name: "AI usage limits" });
  const input = budget.getByLabel("Daily AI request limit");
  await expect(input).toBeVisible();
  await input.fill("0");
  await budget.getByRole("button", { name: "Save AI request limit" }).click();
  await expect(budget).toContainText("0 remaining");
  const refreshed = page.waitForResponse(
    (r) =>
      r.url().endsWith("/usage") &&
      r.request().method() === "GET" &&
      r.status() === 200,
  );
  await budget.getByRole("button", { name: "Refresh AI usage" }).click();
  await refreshed;
  await expect(input).toHaveValue("0");
  await input.fill("125");
  await budget.getByRole("button", { name: "Save AI request limit" }).click();
  await expect(budget).toContainText("125 remaining");
});
