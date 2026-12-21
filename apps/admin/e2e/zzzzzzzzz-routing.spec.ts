import { test, expect } from "@playwright/test";

test("owner connects and disconnects a separate backup model", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByText("Optional backup AI model", { exact: true }).click();
  const backup = page
    .locator("details")
    .filter({ hasText: "Optional backup AI model" });
  await expect(
    backup.getByRole("button", { name: "Test saved backup" }),
  ).toBeDisabled();
  await backup.getByLabel("Backup AI provider").selectOption("nvidia");
  await backup.getByLabel("Backup model ID").fill("backup-test-model");
  await backup
    .getByLabel("Backup provider API key")
    .fill("synthetic-backup-key");
  await backup.getByRole("checkbox").check();
  await backup.getByRole("button", { name: "Save backup provider" }).click();
  await expect(backup).toContainText("Backup connected.");
  await expect(backup.getByLabel("Backup provider API key")).toHaveValue("");
  await expect(
    backup.getByRole("button", { name: "Test saved backup" }),
  ).toBeEnabled();
  await page.getByText("Optional backup AI model", { exact: true }).click();
  await page.getByText("Optional backup AI model", { exact: true }).click();
  await expect(backup.getByLabel("Backup model ID")).toHaveValue(
    "backup-test-model",
  );
  await backup.getByRole("button", { name: "Disconnect backup" }).click();
  await expect(backup).toContainText("No backup connected.");
  await expect(
    backup.getByRole("button", { name: "Test saved backup" }),
  ).toBeDisabled();
});
