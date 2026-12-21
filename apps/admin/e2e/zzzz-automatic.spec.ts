import { test, expect } from "@playwright/test";

test("automatic mode returns a complete approved FAQ without an AI server", async ({
  page,
}) => {
  test.setTimeout(60_000);
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "New chatbot" }).click();
  await page
    .getByLabel("Assistant name", { exact: true })
    .fill("Automatic answer acceptance");
  await page.getByRole("button", { name: "Create assistant" }).click();
  await page.getByRole("button", { name: "Save & continue" }).click();
  await page.getByText("Add a structured FAQ").click();
  await page
    .getByLabel("FAQ question", { exact: true })
    .fill("When does the library open?");
  await page
    .getByLabel("FAQ answer", { exact: true })
    .fill("The library opens at seven.");
  await page.getByRole("button", { name: "Add approved FAQ" }).click();
  await expect(
    page
      .locator(".source-list article")
      .filter({ hasText: "FAQ - When does the library open?" }),
  ).toContainText("ready", { timeout: 20000 });
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByRole("button", { name: "Start private test" }).click();
  const frame = page.frameLocator('iframe[title="Private chatbot test"]');
  await frame.getByLabel("Answer mode").selectOption("auto");
  await frame.getByLabel("Your question").fill("When does the library open?");
  await frame.getByRole("button", { name: "Send message" }).click();
  await expect(frame.getByRole("log")).toContainText(
    "[1] The library opens at seven.",
  );
  await expect(frame.getByRole("log")).not.toContainText(
    "Relevant passages from your sources:",
  );
});
