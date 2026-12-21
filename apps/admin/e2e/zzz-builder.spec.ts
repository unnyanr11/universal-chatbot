import { test, expect } from "@playwright/test";

test("no-code builder creates, trains, previews, publishes and shares a chatbot", async ({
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
    .fill("Builder acceptance");
  await page.getByRole("button", { name: "Create assistant" }).click();
  await page
    .getByRole("textbox", { name: "Welcome message", exact: true })
    .fill("Welcome to the builder");
  await expect(page.locator(".builder-phone")).toContainText(
    "Welcome to the builder",
  );
  await page.getByRole("button", { name: "Save & continue" }).click();
  await page.getByText("Write information or FAQs directly").click();
  await page.getByLabel("Source title").fill("Builder hours");
  await page
    .getByLabel("Information", { exact: true })
    .fill("The demonstration office opens at 08:30.");
  await page.getByRole("button", { name: "Add written source" }).click();
  await expect(
    page
      .locator(".source-list article")
      .filter({ hasText: "Builder hours.txt" }),
  ).toContainText("ready", { timeout: 20000 });
  await page.getByRole("button", { name: "Knowledge", exact: true }).click();
  await page.getByLabel("Test question 1").fill("When does the office open?");
  await page.getByLabel("Expected phrase 1").fill("08:30");
  await page.getByRole("button", { name: "Run knowledge tests" }).click();
  await expect(page.getByText("1 / 1 retrieval checks passed")).toBeVisible();
  await page.getByRole("button", { name: "Builder", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Teach your assistant" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByRole("button", { name: "Start private test" }).click();
  const frame = page.frameLocator('iframe[title="Private chatbot test"]');
  await frame.getByLabel("Your question").fill("When does the office open?");
  await frame.getByRole("button", { name: "Send message" }).click();
  await expect(frame.getByRole("log")).toContainText("08:30");
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Publish approved chatbot" }),
  ).toBeDisabled();
  await page.getByRole("checkbox", { name: /I have reviewed/ }).check();
  await page.getByRole("button", { name: "Publish approved chatbot" }).click();
  await expect(
    page.getByRole("heading", { name: "Publish and install" }),
  ).toBeVisible();
  await page
    .getByRole("checkbox", { name: "Enable public guest chat" })
    .check();
  await page.getByRole("button", { name: "Save public integration" }).click();
  await expect(page.getByText(/Integration saved/)).toBeVisible();
  const link = await page.getByLabel("Shareable chat link").inputValue();
  await page.goto(link);
  await expect(
    page.getByRole("heading", { name: "Builder acceptance" }),
  ).toBeVisible();
  await page.getByLabel("Your question").fill("When does the office open?");
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.getByRole("log")).toContainText("08:30");
  await page.getByRole("button", { name: "Helpful", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Helpful", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
});
