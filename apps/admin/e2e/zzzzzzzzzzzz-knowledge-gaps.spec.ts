import { test, expect } from "@playwright/test";

test("visitor opts in and owner turns missing answer into a draft FAQ", async ({
  page,
  request,
}) => {
  test.setTimeout(90_000);
  const login = await request.post("/v1/sessions", {
    data: { email: "owner@cedar.example", password: "synthetic-e2e-password" },
  });
  const headers = {
    Authorization: `Bearer ${(await login.json()).access_token}`,
  };
  const project = (
    await (await request.get("/v1/projects", { headers })).json()
  ).items[0].id;
  const created = await request.post(`/v1/projects/${project}/assistants`, {
    headers,
    data: {
      name: "Knowledge gaps acceptance",
      welcome_message: "Ask a question.",
    },
  });
  const assistant = (await created.json()).id;
  const root = `/v1/assistants/${assistant}`;
  const config = await (
    await request.get(root + "/configuration", { headers })
  ).json();
  const saved = await request.put(root + "/configuration", {
    headers,
    data: {
      revision: config.revision,
      configuration: config.configuration,
    },
  });
  expect(
    (
      await request.post(root + "/publish", {
        headers,
        data: { revision: (await saved.json()).revision },
      })
    ).status(),
  ).toBe(200);
  expect(
    (
      await request.put(root + "/integration", {
        headers,
        data: { revision: 0, enabled: true, daily_limit: 100 },
      })
    ).status(),
  ).toBe(200);
  await page.goto(`/chat.html?assistant=${assistant}`);
  const share = page.getByRole("checkbox", { name: /Share this question/ });
  await expect(share).not.toBeChecked();
  await page.getByLabel("Your question").fill("Do you offer weekend delivery?");
  await share.check();
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.getByRole("log")).toContainText(
    "don't have enough information",
  );
  await expect(share).not.toBeChecked();

  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByLabel("Assistant", { exact: true }).selectOption(assistant);
  await page.getByRole("button", { name: "Knowledge", exact: true }).click();
  await page.getByRole("button", { name: "Find knowledge gaps" }).click();
  await expect(
    page.getByText("Do you offer weekend delivery?", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Create FAQ", exact: true }).click();
  await expect(page.getByLabel("Draft FAQ question")).toHaveValue(
    "Do you offer weekend delivery?",
  );
  await page.getByLabel("Draft FAQ question").clear();
  await page
    .getByLabel("Draft FAQ question")
    .fill("Do you offer weekend delivery?");
  await page
    .getByLabel("Draft FAQ answer")
    .fill("Yes, delivery is available on Saturdays.");
  await page.getByRole("button", { name: "Add FAQ to draft" }).click();
  await expect(
    page.getByText("FAQ accepted for indexing.", { exact: false }),
  ).toBeVisible();
  await expect(
    page
      .locator(".source-list article")
      .filter({ hasText: "FAQ - Do you offer weekend delivery?.txt" }),
  ).toContainText("ready", { timeout: 20000 });
});
