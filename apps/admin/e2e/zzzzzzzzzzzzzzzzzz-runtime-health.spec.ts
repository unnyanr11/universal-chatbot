import { expect, test } from "@playwright/test";

test("runtime health loads on demand, refreshes and checks AI separately", async ({
  page,
}) => {
  let snapshots = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/runtime-health")) snapshots++;
  });
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await expect(page.getByRole("combobox", { name: "Assistant" })).toBeVisible();
  expect(snapshots).toBe(0);
  await page
    .getByRole("button", { name: "Runtime health", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Runtime optimization settings" }),
  ).toBeVisible();
  await expect(page.getByText("Not checked here yet")).toBeVisible();
  expect(snapshots).toBe(1);
  await page.getByRole("button", { name: "Check AI connection" }).click();
  await expect(page.getByText("Not checked here yet")).toHaveCount(0);
  expect(snapshots).toBe(1);
  await page.getByRole("button", { name: "Refresh snapshot" }).click();
  await expect(
    page.getByRole("heading", { name: "Runtime optimization settings" }),
  ).toBeVisible();
  expect(snapshots).toBe(2);
});
