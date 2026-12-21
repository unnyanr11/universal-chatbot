import { test, expect } from "@playwright/test";

test("setup guide links to real configuration and unsaved edits cannot be published", async ({
  page,
}) => {
  test.setTimeout(60_000);
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "Setup guide", exact: true }).click();
  await expect(
    page
      .getByRole("list", { name: "Assistant setup steps" })
      .getByRole("listitem"),
  ).toHaveCount(4);
  await page.getByRole("button", { name: "Personalise assistant" }).click();
  await expect(
    page.getByRole("heading", { name: "Connect your AI service" }),
  ).toBeVisible();
  const name = page.getByLabel("Name", { exact: true });
  const originalName = await name.inputValue();
  await name.fill("Updated draft name");
  await expect(
    page.getByText(
      "You have unsaved changes. Save your draft before publishing or leaving this page.",
    ),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Publish saved draft", exact: true }),
  ).toBeDisabled();
  await name.fill(originalName);
  await page.getByRole("button", { name: "Setup guide", exact: true }).click();
  await page
    .getByRole("button", { name: "Add knowledge", exact: true })
    .click();
  await expect(
    page.getByLabel("Upload source", { exact: true }),
  ).toBeAttached();
  await page.getByLabel("Upload source", { exact: true }).setInputFiles([
    {
      name: "setup-hours.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Office opens at nine."),
    },
    {
      name: "setup-services.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Service enquiries are welcome."),
    },
  ]);
  await expect(
    page.getByText("setup-hours.txt", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("setup-services.txt", { exact: true }),
  ).toBeVisible();
  await page.getByText("Write information or FAQs directly").click();
  await page.getByLabel("Source title").fill("Setup FAQs");
  await page
    .getByLabel("Information", { exact: true })
    .fill("Q: Where is the office?\nA: Cedar Street.");
  await page.getByRole("button", { name: "Add written source" }).click();
  await expect(page.getByText("Setup FAQs.txt", { exact: true })).toBeVisible();
  // The browser suite shares a seeded workspace. Leave it as we found it.
  for (const title of [
    "setup-hours.txt",
    "setup-services.txt",
    "Setup FAQs.txt",
  ]) {
    const row = page.locator(".source-list article").filter({ hasText: title });
    page.once("dialog", (dialog) => dialog.accept());
    await row.getByRole("button", { name: "Remove", exact: true }).click();
    await expect(row).toHaveCount(0);
  }
  await page.getByRole("button", { name: "Integrate", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Platform", exact: true })
    .selectOption("html");
  await page.getByLabel("Chat button text").fill("Ask our team");
  await expect(
    page.locator("pre").filter({ hasText: "widget-loader.js" }),
  ).toContainText('data-label="Ask our team"');
  await page.getByRole("button", { name: "Setup guide", exact: true }).click();
  await page
    .getByRole("button", { name: "Test assistant", exact: false })
    .click();
  await expect(
    page.getByRole("heading", { name: "Chat", exact: true }),
  ).toBeVisible();
});
