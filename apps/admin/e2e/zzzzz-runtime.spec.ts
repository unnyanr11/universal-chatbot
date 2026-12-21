import { test, expect } from "@playwright/test";

test("public workspace connects a user-owned server without calling hosted workload APIs", async ({
  page,
}) => {
  test.setTimeout(60_000);
  const requests: string[] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith("/v1/")) requests.push(path);
  });
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@offload.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await expect(
    page.getByRole("heading", { name: "Your infrastructure" }),
  ).toBeVisible();
  await expect(
    page.getByText(
      "python scripts/setup.py --deployment-mode runtime --local --source-only --no-local-embeddings",
      { exact: true },
    ),
  ).toBeVisible();
  await page.getByLabel("Where will it run?").selectOption("server");
  await page.getByLabel("Public domain").fill("evil.test;echo test");
  await expect(
    page.getByRole("button", { name: "Copy setup command" }),
  ).toHaveCount(0);
  await page.getByLabel("Public domain").fill("chat.example.test");
  await page.getByLabel("Answer engine").selectOption("cloud");
  await expect(
    page.getByText(
      "python3 scripts/setup.py --deployment-mode runtime --domain chat.example.test --no-browser --provider openai --no-local-embeddings",
      { exact: true },
    ),
  ).toBeVisible();
  await page
    .getByLabel("Chatbot server address")
    .fill("https://chat.example.test");
  await page.getByRole("button", { name: "Save server address" }).click();
  await expect(
    page.getByRole("link", { name: "Open your chatbot studio" }),
  ).toHaveAttribute("href", "https://chat.example.test");
  await page.getByRole("button", { name: "Show existing sources" }).click();
  await expect(page.getByText("No previously stored sources.")).toBeVisible();
  expect(
    requests.some((path) =>
      /\/(chat|documents|services|bookings|provider|tools|assistants)(\/|$)/.test(
        path,
      ),
    ),
  ).toBe(false);
});
