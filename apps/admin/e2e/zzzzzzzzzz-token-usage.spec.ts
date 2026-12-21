import { test, expect } from "@playwright/test";

test("owners record model-specific token rates without making a billed call", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByLabel("AI provider", { exact: true }).selectOption("nvidia");
  await page.getByLabel("Provider model ID").fill("synthetic-rate-model");
  await page.getByLabel("Provider API key").fill("synthetic-key-rate-test");
  await page.getByRole("checkbox", { name: /Allow this service/ }).check();
  await page.getByRole("button", { name: "Save AI provider" }).click();
  await expect(page.getByText(/Provider saved/)).toBeVisible();
  await page
    .getByText("Token usage and estimated cost", { exact: true })
    .click();
  const meter = page.getByRole("region", { name: "primary token usage" });
  await expect(meter).toContainText("synthetic-rate-model");
  await meter.getByLabel("Input USD per million tokens").fill("1.25");
  await meter.getByLabel("Output USD per million tokens").fill("5");
  await meter.getByRole("button", { name: "Save primary rates" }).click();
  await expect(
    meter.getByRole("button", { name: "Save primary rates" }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "Refresh token usage" }).click();
  await expect(meter.getByLabel("Input USD per million tokens")).toHaveValue(
    "1.25",
  );
  await expect(meter.getByLabel("Output USD per million tokens")).toHaveValue(
    "5",
  );
  await expect(meter).toContainText("Not available");
});
