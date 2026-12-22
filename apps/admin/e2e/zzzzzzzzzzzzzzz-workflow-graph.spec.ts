import { expect, test } from "@playwright/test";

test("create a routed workflow and inspect its executed branch", async ({
  page,
}) => {
  test.setTimeout(90_000);
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "Workflows", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Starting template" })
    .selectOption("routing");
  await page.getByRole("button", { name: "Use template" }).click();
  const preview = page.getByRole("region", { name: "Draft path preview" });
  await preview.getByRole("button", { name: "Preview without saving" }).click();
  await preview
    .getByLabel("Type support or sales (test value)", { exact: true })
    .fill("support");
  await preview.getByRole("button", { name: "Run local preview" }).click();
  await expect(preview).toContainText("Path completed");
  await expect(preview).toContainText("Matched → step 3");
  await expect(preview).toContainText("You selected support.");
  await expect(preview).not.toContainText("You selected sales");
  await preview.getByRole("button", { name: "Close preview" }).click();

  await page.getByRole("button", { name: /2\. If \/ otherwise/ }).click();
  await expect(
    page.getByRole("combobox", { name: "If matched, go to" }),
  ).toHaveValue("2");
  await expect(
    page.getByRole("combobox", { name: "Otherwise, go to" }),
  ).toHaveValue("3");
  await page.getByRole("button", { name: /3\. Show a message/ }).click();
  await page
    .getByRole("textbox", { name: "Value", exact: true })
    .fill("Support queue selected.");
  await page
    .getByRole("button", { name: "Save workflow", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Start dry run" }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "Start dry run" }).click();
  await page.getByLabel("Input value").fill("support");
  await page.getByRole("button", { name: "Continue workflow" }).click();
  await expect(page.locator(".receipt .badge")).toHaveText("succeeded");
  await expect(page.locator(".receipt")).toContainText("Matched → step 3");
  await expect(page.locator(".receipt")).toContainText(
    "Support queue selected.",
  );
  await expect(page.locator(".receipt")).not.toContainText(
    "You selected sales",
  );
  await page.getByRole("button", { name: "Start dry run" }).click();
  await page.getByLabel("Input value").fill("sales");
  await page.getByRole("button", { name: "Continue workflow" }).click();
  await expect(page.locator(".receipt .badge")).toHaveText("succeeded");
  await expect(page.locator(".receipt")).toContainText("Otherwise → step 4");
  await expect(page.locator(".receipt")).toContainText("You selected sales");
});
