import { test, expect } from "@playwright/test";

test("import a portable profile as a new unpublished assistant", async ({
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
  await page.getByText("Import assistant profile", { exact: true }).click();
  await page.getByLabel("Assistant profile (.json)").setInputFiles({
    name: "portable.json",
    mimeType: "application/json",
    buffer: Buffer.from(
      JSON.stringify({
        name: "Portable profile acceptance",
        welcome_message: "Welcome from the imported profile",
        allowed_domains: ["old.example.test"],
      }),
    ),
  });
  await page.getByRole("button", { name: "Import private draft" }).click();
  await expect(
    page.getByRole("textbox", { name: "Welcome message", exact: true }),
  ).toHaveValue("Welcome from the imported profile");
  await expect(
    page.getByText(/Profile imported as a private draft/),
  ).toBeVisible();
});
